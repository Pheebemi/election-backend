from django.db import models
from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """Custom user model with clerk/admin distinction"""
    CLERK = 'clerk'
    ADMIN = 'admin'
    ROLE_CHOICES = [
        (CLERK, 'Data Clerk'),
        (ADMIN, 'Admin'),
    ]
    
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default=CLERK)
    assigned_lgas = models.ManyToManyField(
        'LocalGovernmentArea', blank=True, related_name='assigned_clerks',
        help_text='LGAs this clerk may access. Admins can access every LGA regardless.',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        # A brand-new superuser (created via `createsuperuser`, which never
        # prompts for role) should be an app admin by default. Any later,
        # explicit change of `role` is respected — so demoting a superuser to
        # clerk actually demotes them.
        if self._state.adding and self.is_superuser and self.role == self.CLERK:
            self.role = self.ADMIN
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"

    @property
    def is_clerk(self):
        return self.role == self.CLERK

    @property
    def is_admin(self):
        # Role is the single source of truth for app-level admin rights.
        # (Django's is_superuser still governs the Django /admin/ site, but not
        # the app's clerk-assignment features.)
        return self.role == self.ADMIN


class LocalGovernmentArea(models.Model):
    """Local Government Area (LGA) model"""
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=10, null=True, blank=True)
    dataset = models.CharField(max_length=20, default='main', db_index=True,
                               help_text="Which portal this record belongs to, e.g. 'main' or 'apc'")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Local Government Area'
        verbose_name_plural = 'Local Government Areas'
        unique_together = [('name', 'dataset'), ('code', 'dataset')]

    def __str__(self):
        # Include the dataset so main vs apc LGAs are distinguishable in the
        # Django admin pickers (both portals share identical LGA names).
        return f"{self.name} ({self.dataset})"


class Ward(models.Model):
    """Ward model - belongs to an LGA"""
    name = models.CharField(max_length=100)
    lga = models.ForeignKey(LocalGovernmentArea, on_delete=models.CASCADE, related_name='wards')
    code = models.CharField(max_length=20, null=True, blank=True)
    dataset = models.CharField(max_length=20, default='main', db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['lga', 'name']
        unique_together = ['name', 'lga']

    def save(self, *args, **kwargs):
        # Keep dataset in sync with the parent LGA
        if self.lga_id:
            self.dataset = self.lga.dataset
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.lga.name})"


class PollingUnit(models.Model):
    """Polling Unit model - belongs to a Ward"""
    name = models.CharField(max_length=100)
    ward = models.ForeignKey(Ward, on_delete=models.CASCADE, related_name='polling_units')
    code = models.CharField(max_length=30, null=True, blank=True)
    registered_voters = models.IntegerField(default=0)
    dataset = models.CharField(max_length=20, default='main', db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['ward__lga', 'ward', 'name']
        unique_together = ['name', 'ward']

    def save(self, *args, **kwargs):
        if self.ward_id:
            self.dataset = self.ward.dataset
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.ward.name}, {self.ward.lga.name})"
    
    @property
    def lga(self):
        return self.ward.lga


class Election(models.Model):
    """One election the portal collates (e.g. Governorship, Presidential).

    Results, ward overrides and the change history each belong to one election;
    the polling-unit structure and the parties are shared by all of them."""
    GOVERNORSHIP = 'governorship'
    PRESIDENTIAL = 'presidential'

    slug = models.SlugField(max_length=30, unique=True)
    name = models.CharField(max_length=60)
    order = models.PositiveSmallIntegerField(default=0)
    parties = models.ManyToManyField(
        'PoliticalParty', blank=True, related_name='elections',
        help_text='The parties tracked in this election. Leave empty to track every party.')

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return self.name

    def party_list(self):
        """The parties tracked in this election (every party when none are chosen)."""
        chosen = self.parties.all()
        return chosen if chosen.exists() else PoliticalParty.objects.all()


def default_election():
    """The election results belong to when none is named: Governorship (the original one)."""
    election, _ = Election.objects.get_or_create(
        slug=Election.GOVERNORSHIP, defaults={'name': 'Governorship', 'order': 0})
    return election.pk


class PoliticalParty(models.Model):
    """Political Party model"""
    name = models.CharField(max_length=100, unique=True)
    abbreviation = models.CharField(max_length=20, unique=True)
    color = models.CharField(max_length=7, default='#000000', help_text='Hex color code')
    logo = models.ImageField(upload_to='party_logos/', null=True, blank=True)
    # Logos added from the portal live in the database (Vercel's disk is read-only).
    logo_data = models.BinaryField(null=True, blank=True, editable=False)
    logo_type = models.CharField(max_length=30, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['name']
        verbose_name_plural = 'Political Parties'
    
    def __str__(self):
        return f"{self.name} ({self.abbreviation})"
    
    @property
    def logo_url(self):
        if self.logo and hasattr(self.logo, 'url'):
            return self.logo.url
        if self.logo_data:
            from django.urls import reverse
            return reverse('web:party_logo', args=[self.pk]) + f'?v={int(self.updated_at.timestamp())}'
        return None


class ElectionResult(models.Model):
    """Election Result model - votes per party per polling unit"""
    election = models.ForeignKey(Election, on_delete=models.PROTECT, default=default_election, related_name='+')
    polling_unit = models.ForeignKey(PollingUnit, on_delete=models.CASCADE, related_name='results')
    party = models.ForeignKey(PoliticalParty, on_delete=models.CASCADE, related_name='results')
    votes = models.IntegerField(default=0)
    dataset = models.CharField(max_length=20, default='main', db_index=True)
    entered_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='entered_results')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['polling_unit', 'party']
        unique_together = ['election', 'polling_unit', 'party']
        indexes = [
            models.Index(fields=['polling_unit', 'party']),
            models.Index(fields=['party']),
            models.Index(fields=['dataset']),
        ]

    def save(self, *args, **kwargs):
        if self.polling_unit_id:
            self.dataset = self.polling_unit.dataset
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.party.abbreviation}: {self.votes} votes at {self.polling_unit.name}"
    
    @property
    def lga(self):
        return self.polling_unit.lga
    
    @property
    def ward(self):
        return self.polling_unit.ward


class WardResult(models.Model):
    """Ward-level result override — replaces polling unit aggregation for this ward+party when present."""
    election = models.ForeignKey(Election, on_delete=models.PROTECT, default=default_election, related_name='+')
    ward = models.ForeignKey(Ward, on_delete=models.CASCADE, related_name='ward_results')
    party = models.ForeignKey(PoliticalParty, on_delete=models.CASCADE, related_name='ward_results')
    votes = models.IntegerField(default=0)
    dataset = models.CharField(max_length=20, default='main', db_index=True)
    entered_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='entered_ward_results')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['ward', 'party']
        unique_together = ['election', 'ward', 'party']
        indexes = [
            models.Index(fields=['ward', 'party']),
            models.Index(fields=['ward']),
            models.Index(fields=['dataset']),
        ]

    def save(self, *args, **kwargs):
        if self.ward_id:
            self.dataset = self.ward.dataset
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.party.abbreviation}: {self.votes} votes at Ward {self.ward.name} (override)"


class ResultChange(models.Model):
    """One change to a polling-unit result or ward override: who, when, from what to what.

    Rows are written automatically (see signals.py) and never edited."""
    CREATED = 'created'
    UPDATED = 'updated'
    DELETED = 'deleted'
    ACTION_CHOICES = [(CREATED, 'Created'), (UPDATED, 'Changed'), (DELETED, 'Deleted')]
    POLLING_UNIT = 'pu'
    WARD = 'ward'
    KIND_CHOICES = [(POLLING_UNIT, 'Polling unit'), (WARD, 'Ward override')]

    election = models.ForeignKey(Election, on_delete=models.PROTECT, default=default_election, related_name='+')
    kind = models.CharField(max_length=4, choices=KIND_CHOICES)
    action = models.CharField(max_length=8, choices=ACTION_CHOICES)
    dataset = models.CharField(max_length=20, default='main', db_index=True)
    lga = models.ForeignKey(LocalGovernmentArea, on_delete=models.SET_NULL, null=True, related_name='+')
    ward = models.ForeignKey(Ward, on_delete=models.SET_NULL, null=True, related_name='+')
    polling_unit = models.ForeignKey(PollingUnit, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    party = models.ForeignKey(PoliticalParty, on_delete=models.SET_NULL, null=True, related_name='+')
    # Snapshots, so the record still reads correctly if names change or rows go.
    place = models.CharField(max_length=255)
    party_abbreviation = models.CharField(max_length=20)
    old_votes = models.IntegerField(null=True, blank=True)
    new_votes = models.IntegerField(null=True, blank=True)
    changed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='result_changes')
    changed_by_name = models.CharField(max_length=150, blank=True)
    changed_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-changed_at', '-id']
        indexes = [models.Index(fields=['dataset', '-changed_at'])]

    def __str__(self):
        return f"{self.place} {self.party_abbreviation}: {self.old_votes} -> {self.new_votes}"


# ---------------------------------------------------------------------------
# APC portal proxy models
#
# These share the exact same database tables as the models above (no extra
# storage) but let the Django admin show a SEPARATE "APC portal" section whose
# lists only contain rows tagged dataset='apc'. The originals stay scoped to
# 'main'. See admin.py for the per-dataset filtering.
# ---------------------------------------------------------------------------

class ApcLocalGovernmentArea(LocalGovernmentArea):
    class Meta:
        proxy = True
        verbose_name = 'Local Government Area (APC)'
        verbose_name_plural = 'Local Government Areas (APC)'


class ApcWard(Ward):
    class Meta:
        proxy = True
        verbose_name = 'Ward (APC)'
        verbose_name_plural = 'Wards (APC)'


class ApcPollingUnit(PollingUnit):
    class Meta:
        proxy = True
        verbose_name = 'Polling Unit (APC)'
        verbose_name_plural = 'Polling Units (APC)'


class ApcElectionResult(ElectionResult):
    class Meta:
        proxy = True
        verbose_name = 'Election Result (APC)'
        verbose_name_plural = 'Election Results (APC)'


class ApcWardResult(WardResult):
    class Meta:
        proxy = True
        verbose_name = 'Ward Result (APC)'
        verbose_name_plural = 'Ward Results (APC)'


class LoginFailure(models.Model):
    """One wrong-password attempt. Too many for one username in a short time locks that username out for a while."""
    username = models.CharField(max_length=150, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']


class WardSheet(models.Model):
    """The photo of a ward's EC8B collation form, one per ward per election.

    The picture itself lives in Vercel Blob; ``url`` is never shown to browsers. The portal
    serves it only to admins and to clerks assigned to the ward's LGA."""
    election = models.ForeignKey(Election, on_delete=models.CASCADE, related_name='sheets')
    ward = models.ForeignKey(Ward, on_delete=models.CASCADE, related_name='sheets')
    url = models.URLField(max_length=600)
    pathname = models.CharField(max_length=300)
    size = models.PositiveIntegerField(default=0)
    uploaded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='uploaded_sheets')
    uploaded_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [('election', 'ward')]
        ordering = ['ward__lga__name', 'ward__name']

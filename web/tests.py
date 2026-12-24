from django.test import TestCase, override_settings

from election.models import (
    Election, ElectionResult, LocalGovernmentArea, PoliticalParty, PollingUnit, ResultChange, User, Ward, WardResult,
)
from web import services


@override_settings(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class PortalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user('chief', password='pw-123456!', role=User.ADMIN)
        cls.clerk = User.objects.create_user('clerk', password='pw-123456!')
        cls.jalingo = LocalGovernmentArea.objects.create(name='Jalingo', code='07')
        cls.wukari = LocalGovernmentArea.objects.create(name='Wukari', code='16')
        cls.clerk.assigned_lgas.add(cls.jalingo)
        cls.ward = Ward.objects.create(name='Barade', lga=cls.jalingo)
        cls.ward_w = Ward.objects.create(name='Puje', lga=cls.wukari)
        cls.pu = PollingUnit.objects.create(name='Barade Primary School', ward=cls.ward)
        cls.pu_w = PollingUnit.objects.create(name='Puje Market', ward=cls.ward_w)
        cls.apc = PoliticalParty.objects.create(name='All Progressives Congress', abbreviation='APC', color='#264b5e')
        cls.pdp = PoliticalParty.objects.create(name='Peoples Democratic Party', abbreviation='PDP', color='#f23d0e')
        ElectionResult.objects.create(polling_unit=cls.pu_w, party=cls.pdp, votes=40)

    def test_public_pages(self):
        for url in ['/', '/present/', '/login/']:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
        r = self.client.get('/')
        self.assertContains(r, 'PDP leads')
        self.assertContains(r, 'Wukari')

    def test_dashboard_needs_login(self):
        for url in ['/dashboard/', '/dashboard/progress/', '/dashboard/reports/', '/print/lga/?id=1']:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertTrue(r['Location'].startswith('/login/'), url)

    def test_login_then_dashboard(self):
        r = self.client.post('/login/', {'username': 'clerk', 'password': 'pw-123456!'})
        self.assertRedirects(r, '/dashboard/', fetch_redirect_response=False)
        r = self.client.get('/dashboard/')
        self.assertContains(r, 'Barade Primary School')
        self.assertNotContains(r, 'Puje')  # not assigned to Wukari

    def test_clerk_saves_polling_unit_results(self):
        self.client.force_login(self.clerk)
        r = self.client.post('/dashboard/', {
            'lga': self.jalingo.id, 'ward': self.ward.id, 'pu': self.pu.id,
            f'party_{self.apc.id}': '120', f'party_{self.pdp.id}': '',
        })
        self.assertEqual(r.status_code, 302)
        votes = dict(ElectionResult.objects.filter(polling_unit=self.pu).values_list('party__abbreviation', 'votes'))
        self.assertEqual(votes, {'APC': 120, 'PDP': 0})
        change = ResultChange.objects.get(polling_unit=self.pu, party=self.apc)
        self.assertEqual(change.changed_by, self.clerk)

    def test_clerk_cannot_save_outside_assigned_lga(self):
        self.client.force_login(self.clerk)
        self.client.post('/dashboard/', {
            'lga': self.wukari.id, 'ward': self.ward_w.id, 'pu': self.pu_w.id, f'party_{self.apc.id}': '999',
        })
        self.assertFalse(ElectionResult.objects.filter(polling_unit=self.pu_w, party=self.apc).exists())

    def test_ward_override(self):
        self.client.force_login(self.admin)
        self.client.post('/dashboard/', {
            'mode': 'ward', 'lga': self.jalingo.id, 'ward': self.ward.id, f'party_{self.apc.id}': '500',
        })
        self.assertEqual(WardResult.objects.get(ward=self.ward, party=self.apc).votes, 500)

    def test_admin_pages_and_clerk_redirect(self):
        self.client.force_login(self.clerk)
        self.assertRedirects(self.client.get('/dashboard/clerks/'), '/dashboard/', fetch_redirect_response=False)
        self.assertRedirects(self.client.get('/dashboard/history/'), '/dashboard/', fetch_redirect_response=False)
        self.client.force_login(self.admin)
        for url in ['/dashboard/clerks/', '/dashboard/history/', '/dashboard/progress/',
                    f'/print/lga/?id={self.wukari.id}']:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_admin_creates_and_assigns_clerk(self):
        self.client.force_login(self.admin)
        r = self.client.post('/dashboard/clerks/', {
            'action': 'create', 'username': 'newbie', 'password': 'S3cure-pass-xyz', 'confirm': 'S3cure-pass-xyz',
            'lga_ids': [self.wukari.id],
        })
        self.assertEqual(r.status_code, 302)
        newbie = User.objects.get(username='newbie')
        self.assertEqual(list(newbie.assigned_lgas.all()), [self.wukari])
        self.client.post('/dashboard/clerks/', {'action': 'assign', 'clerk': newbie.id,
                                                'lga_ids': [self.jalingo.id, self.wukari.id]})
        self.assertEqual(newbie.assigned_lgas.count(), 2)

    def test_mismatched_passwords_rejected(self):
        self.client.force_login(self.admin)
        r = self.client.post('/dashboard/clerks/', {
            'action': 'create', 'username': 'x1', 'password': 'S3cure-pass-xyz', 'confirm': 'other-pass-xyz'})
        self.assertContains(r, 'Passwords do not match.')
        self.assertFalse(User.objects.filter(username='x1').exists())

    def test_exports(self):
        self.client.force_login(self.admin)
        r = self.client.get('/dashboard/reports/export.csv')
        self.assertEqual(r.status_code, 200)
        self.assertIn('Puje Market', r.content.decode())
        r = self.client.get('/dashboard/reports/export.xlsx')
        self.assertEqual(r.content[:2], b'PK')

    def test_api_still_served(self):
        self.assertEqual(self.client.get('/api/polling-units/stats/').status_code, 200)


def _png(size=(40, 40), colour=(200, 30, 30)):
    import io
    from PIL import Image
    out = io.BytesIO()
    Image.new('RGB', size, colour).save(out, 'PNG')
    return out.getvalue()


@override_settings(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class ElectionTests(TestCase):
    """Governorship and Presidential results are kept apart."""

    @classmethod
    def setUpTestData(cls):
        from election.models import Election
        cls.gov = Election.objects.get(slug='governorship')
        cls.pres = Election.objects.get(slug='presidential')
        cls.admin = User.objects.create_user('chief', password='pw-123456!', role=User.ADMIN)
        cls.clerk = User.objects.create_user('clerk', password='pw-123456!')
        cls.lga = LocalGovernmentArea.objects.create(name='Jalingo', code='07')
        cls.clerk.assigned_lgas.add(cls.lga)
        cls.ward = Ward.objects.create(name='Barade', lga=cls.lga)
        cls.pu = PollingUnit.objects.create(name='Barade Primary School', ward=cls.ward)
        cls.pu2 = PollingUnit.objects.create(name='Barade Market', ward=cls.ward)
        cls.apc = PoliticalParty.objects.create(name='All Progressives Congress', abbreviation='APC', color='#264b5e')
        cls.pdp = PoliticalParty.objects.create(name='Peoples Democratic Party', abbreviation='PDP', color='#f23d0e')

    def enter(self, election, apc, pdp, **extra):
        return self.client.post('/dashboard/', {
            'election': election, 'lga': self.lga.id, 'ward': self.ward.id, 'pu': self.pu.id,
            f'party_{self.apc.id}': str(apc), f'party_{self.pdp.id}': str(pdp), **extra})

    def test_elections_exist_and_results_default_to_governorship(self):
        r = ElectionResult.objects.create(polling_unit=self.pu, party=self.apc, votes=5)
        self.assertEqual(r.election, self.gov)

    def test_same_polling_unit_holds_a_result_for_each_election(self):
        self.client.force_login(self.clerk)
        self.enter('governorship', 100, 50)
        self.enter('presidential', 30, 90)
        gov = dict(ElectionResult.objects.filter(election=self.gov, polling_unit=self.pu)
                   .values_list('party__abbreviation', 'votes'))
        pres = dict(ElectionResult.objects.filter(election=self.pres, polling_unit=self.pu)
                    .values_list('party__abbreviation', 'votes'))
        self.assertEqual(gov, {'APC': 100, 'PDP': 50})
        self.assertEqual(pres, {'APC': 30, 'PDP': 90})
        # Saving again updates in place, not a second row.
        self.enter('presidential', 31, 91)
        self.assertEqual(ElectionResult.objects.filter(election=self.pres, polling_unit=self.pu).count(), 2)

    def test_public_page_defaults_to_governorship_and_switches(self):
        ElectionResult.objects.create(polling_unit=self.pu, party=self.apc, votes=100, election=self.gov)
        ElectionResult.objects.create(polling_unit=self.pu, party=self.pdp, votes=300, election=self.pres)
        r = self.client.get('/')
        self.assertContains(r, 'Live · Governorship')
        self.assertContains(r, 'APC leads')
        self.assertContains(r, '?election=presidential')           # the switch
        r = self.client.get('/?election=presidential')
        self.assertContains(r, 'Live · Presidential')
        self.assertContains(r, 'PDP leads')
        self.assertContains(self.client.get('/?election=nonsense'), 'Live · Governorship')  # unknown -> default

    def test_public_page_ignores_the_session(self):
        self.client.force_login(self.clerk)
        self.client.get('/dashboard/?election=presidential')
        self.assertContains(self.client.get('/'), 'Live · Governorship')

    def test_dashboard_remembers_the_chosen_election(self):
        self.client.force_login(self.clerk)
        self.assertContains(self.client.get('/dashboard/'), 'name="election" value="governorship"')
        self.client.get('/dashboard/?election=presidential')
        self.assertContains(self.client.get('/dashboard/progress/'), 'aria-current="true"')
        self.assertContains(self.client.get('/dashboard/'), 'name="election" value="presidential"')

    def test_progress_and_ticks_are_per_election(self):
        self.client.force_login(self.clerk)
        self.enter('governorship', 10, 10)
        r = self.client.get('/dashboard/?election=governorship')
        self.assertContains(r, '✓ Barade Primary School')
        r = self.client.get('/dashboard/?election=presidential')
        self.assertNotContains(r, '✓ Barade Primary School')
        prog = self.client.get('/dashboard/progress/?election=presidential').context['data']
        self.assertEqual(prog['overall']['reported'], 0)
        prog = self.client.get('/dashboard/progress/?election=governorship').context['data']
        self.assertEqual(prog['overall']['reported'], 1)

    def test_ward_override_is_per_election(self):
        self.client.force_login(self.admin)
        self.client.post('/dashboard/', {'election': 'presidential', 'mode': 'ward', 'lga': self.lga.id,
                                         'ward': self.ward.id, f'party_{self.apc.id}': '700'})
        self.assertEqual(WardResult.objects.get(ward=self.ward, party=self.apc).election, self.pres)
        gov = self.client.get('/?election=governorship').context['board']
        pres = self.client.get('/?election=presidential').context['board']
        self.assertEqual(gov['grand_total'], 0)
        self.assertEqual(pres['grand_total'], 700)

    def test_history_and_exports_are_per_election(self):
        self.client.force_login(self.admin)
        self.enter('governorship', 1, 1)
        self.enter('presidential', 2, 2)
        self.assertEqual(ResultChange.objects.filter(election=self.gov).count(), 2)
        self.assertEqual(ResultChange.objects.filter(election=self.pres).count(), 2)
        page = self.client.get('/dashboard/history/?election=presidential')
        self.assertEqual(len(page.context['page_obj']), 2)
        r = self.client.get('/dashboard/reports/export.csv?election=presidential')
        self.assertIn('presidential', r['Content-Disposition'])
        r = self.client.get('/dashboard/reports/export.csv?election=governorship')
        self.assertIn('governorship', r['Content-Disposition'])

    def test_api_takes_an_election(self):
        ElectionResult.objects.create(polling_unit=self.pu, party=self.apc, votes=100, election=self.gov)
        ElectionResult.objects.create(polling_unit=self.pu, party=self.apc, votes=900, election=self.pres)
        gov = self.client.get('/api/results/chart_data/').json()
        pres = self.client.get('/api/results/chart_data/?election=presidential').json()
        self.assertEqual({r['party']: r['votes'] for r in gov['radial']}['APC'], 100)
        self.assertEqual({r['party']: r['votes'] for r in pres['radial']}['APC'], 900)


@override_settings(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class PartyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user('chief', password='pw-123456!', role=User.ADMIN)
        cls.clerk = User.objects.create_user('clerk', password='pw-123456!')
        cls.apc = PoliticalParty.objects.create(name='All Progressives Congress', abbreviation='APC', color='#264b5e')
        cls.lga = LocalGovernmentArea.objects.create(name='Jalingo', code='07')
        cls.ward = Ward.objects.create(name='Barade', lga=cls.lga)
        cls.pu = PollingUnit.objects.create(name='Barade Primary School', ward=cls.ward)

    def add(self, **over):
        from django.core.files.uploadedfile import SimpleUploadedFile
        data = {'action': 'create', 'name': 'Labour Party', 'abbreviation': 'lp', 'color': '#ff0000', **over}
        if 'logo' not in over:
            data['logo'] = SimpleUploadedFile('lp.png', _png(), content_type='image/png')
        return self.client.post('/dashboard/parties/', data)

    def test_only_admins_manage_parties(self):
        self.client.force_login(self.clerk)
        self.assertRedirects(self.client.get('/dashboard/parties/'), '/dashboard/', fetch_redirect_response=False)
        self.add()
        self.assertFalse(PoliticalParty.objects.filter(abbreviation='LP').exists())

    def test_admin_adds_a_party_with_a_logo_and_it_shows_up_everywhere(self):
        self.client.force_login(self.admin)
        r = self.add()
        self.assertRedirects(r, '/dashboard/parties/', fetch_redirect_response=False)
        lp = PoliticalParty.objects.get(abbreviation='LP')
        self.assertEqual((lp.name, lp.color), ('Labour Party', '#ff0000'))
        self.assertTrue(lp.logo_data)
        logo = self.client.get(f'/party-logo/{lp.pk}/')
        self.assertEqual((logo.status_code, logo['Content-Type']), (200, 'image/png'))
        self.client.logout()
        self.assertEqual(self.client.get(f'/party-logo/{lp.pk}/').status_code, 200)   # public scoreboard needs it
        self.client.force_login(self.admin)
        page = self.client.get('/dashboard/?election=presidential')
        self.assertContains(page, f'party_{lp.id}')            # on the entry form for both elections
        self.assertContains(self.client.get('/dashboard/?election=governorship'), f'party_{lp.id}')

    def test_party_without_a_logo_gets_a_coloured_badge(self):
        self.client.force_login(self.admin)
        self.add(logo='')
        lp = PoliticalParty.objects.get(abbreviation='LP')
        self.assertIsNone(lp.logo_url)
        self.assertEqual(self.client.get(f'/party-logo/{lp.pk}/').status_code, 404)

    def test_validation(self):
        self.client.force_login(self.admin)
        r = self.add(name='All Progressives Congress', abbreviation='APC', color='nope')
        for text in ('Pick a colour.', 'already exists'):
            self.assertContains(r, text)
        r = self.add(logo=__import__('django.core.files.uploadedfile', fromlist=['x']).SimpleUploadedFile(
            'x.png', b'<html>not an image</html>', content_type='image/png'))
        self.assertContains(r, 'must be a PNG, JPG or WEBP picture')
        self.assertEqual(PoliticalParty.objects.count(), 1)

    def test_update_and_delete_rules(self):
        self.client.force_login(self.admin)
        self.add()
        lp = PoliticalParty.objects.get(abbreviation='LP')
        self.client.post('/dashboard/parties/', {'action': 'update', 'party': lp.pk, 'name': 'Labour', 'abbreviation': 'LAB',
                                                 'color': '#00ff00', 'remove_logo': '1'})
        lp.refresh_from_db()
        self.assertEqual((lp.name, lp.abbreviation, lp.color, bool(lp.logo_data)), ('Labour', 'LAB', '#00ff00', False))
        ElectionResult.objects.create(polling_unit=self.pu, party=self.apc, votes=3)
        self.client.post('/dashboard/parties/', {'action': 'delete', 'party': self.apc.pk})
        self.assertTrue(PoliticalParty.objects.filter(pk=self.apc.pk).exists())     # has results: kept
        self.client.post('/dashboard/parties/', {'action': 'delete', 'party': lp.pk})
        self.assertFalse(PoliticalParty.objects.filter(pk=lp.pk).exists())


@override_settings(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class TurnoutTests(TestCase):
    """Turnout = votes counted / registered voters, per LGA and for the whole state."""

    @classmethod
    def setUpTestData(cls):
        lga = LocalGovernmentArea.objects.create(name='Jalingo', code='07')
        lga2 = LocalGovernmentArea.objects.create(name='Wukari', code='16')
        ward = Ward.objects.create(name='Barade', lga=lga)
        ward2 = Ward.objects.create(name='Puje', lga=lga2)
        cls.pu = PollingUnit.objects.create(name='Barade School', ward=ward, registered_voters=600)
        cls.pu_b = PollingUnit.objects.create(name='Barade Market', ward=ward, registered_voters=400)
        cls.pu_w = PollingUnit.objects.create(name='Puje Market', ward=ward2, registered_voters=1000)
        cls.apc = PoliticalParty.objects.create(name='All Progressives Congress', abbreviation='APC', color='#264b5e')
        ElectionResult.objects.create(polling_unit=cls.pu, party=cls.apc, votes=250)

    def test_turnout_is_shown_on_the_home_page_and_projector(self):
        r = self.client.get('/')
        self.assertContains(r, '2,000 registered voters')       # 600 + 400 + 1000
        self.assertContains(r, '12.5%')                        # 250 / 2000
        self.assertContains(r, '25.0% turnout')                # Jalingo: 250 / 1000
        self.assertContains(r, '0.0% turnout')                 # Wukari: nothing counted yet
        r = self.client.get('/present/')
        self.assertContains(r, '2,000 registered voters')

    def test_no_registered_voters_hides_turnout(self):
        PollingUnit.objects.update(registered_voters=0)
        r = self.client.get('/')
        self.assertNotContains(r, 'registered voters')
        self.assertNotContains(r, 'turnout')


@override_settings(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class OverVotingTests(TestCase):
    """Clerks see each polling unit's registered voters; admins get an over-voting list for both elections."""

    @classmethod
    def setUpTestData(cls):
        lga = LocalGovernmentArea.objects.create(name='Jalingo', code='07')
        ward = Ward.objects.create(name='Barade', lga=lga)
        cls.pu = PollingUnit.objects.create(name='Barade School', ward=ward, registered_voters=500)
        cls.ok = PollingUnit.objects.create(name='Barade Market', ward=ward, registered_voters=500)
        cls.apc = PoliticalParty.objects.create(name='All Progressives Congress', abbreviation='APC', color='#264b5e')
        cls.pdp = PoliticalParty.objects.create(name='Peoples Democratic Party', abbreviation='PDP', color='#0a8')
        cls.gov = Election.objects.get(slug='governorship')
        cls.pres = Election.objects.get(slug='presidential')
        # Governorship: 450 + 100 = 550 > 500 (over). Presidential: 200 (fine).
        ElectionResult.objects.create(polling_unit=cls.pu, party=cls.apc, votes=450, election=cls.gov)
        ElectionResult.objects.create(polling_unit=cls.pu, party=cls.pdp, votes=100, election=cls.gov)
        ElectionResult.objects.create(polling_unit=cls.pu, party=cls.apc, votes=200, election=cls.pres)
        ElectionResult.objects.create(polling_unit=cls.ok, party=cls.apc, votes=300, election=cls.gov)
        cls.admin = User.objects.create_user('boss', password='pw', role='admin')
        cls.clerk = User.objects.create_user('clerk1', password='pw', role='clerk')
        cls.clerk.assigned_lgas.add(lga)

    def test_clerk_sees_registered_voters_on_entry_page(self):
        self.client.force_login(self.clerk)
        r = self.client.get(f'/dashboard/?lga={self.pu.ward.lga_id}&ward={self.pu.ward_id}&pu={self.pu.id}')
        self.assertContains(r, 'Registered voters')
        self.assertContains(r, 'data-registered="500"')
        self.assertContains(r, 'Over-voting: the total is more than the 500 registered voters')

    def test_admin_page_lists_over_voting_for_both_elections(self):
        self.client.force_login(self.admin)
        r = self.client.get('/dashboard/overvoting/')
        self.assertContains(r, 'Barade School')
        self.assertNotContains(r, 'Barade Market')
        self.assertContains(r, '+50')            # 550 - 500, governorship only
        self.assertContains(r, 'Governorship')
        self.assertContains(r, 'Presidential')
        self.assertContains(r, 'Nothing flagged for Presidential')

    def test_clerk_cannot_open_admin_page(self):
        self.client.force_login(self.clerk)
        self.assertNotEqual(self.client.get('/dashboard/overvoting/').status_code, 200)


@override_settings(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class LoginLockoutTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('lock_clerk', password='Right-pass-123!')

    def bad(self, n):
        for _ in range(n):
            self.client.post('/login/', {'username': 'lock_clerk', 'password': 'wrong'})

    def test_five_wrong_passwords_lock_the_username(self):
        self.bad(5)
        r = self.client.post('/login/', {'username': 'lock_clerk', 'password': 'Right-pass-123!'})
        self.assertEqual(r.status_code, 200)                 # stays on login page
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_four_wrong_then_right_still_works_and_resets(self):
        self.bad(4)
        r = self.client.post('/login/', {'username': 'lock_clerk', 'password': 'Right-pass-123!'})
        self.assertEqual(r.status_code, 302)
        self.bad(4)                                          # counter was reset
        r = self.client.post('/login/', {'username': 'lock_clerk', 'password': 'Right-pass-123!'})
        self.assertEqual(r.status_code, 302)

    def test_lockout_ends_after_the_window(self):
        from datetime import timedelta
        from django.utils import timezone
        from election.models import LoginFailure
        self.bad(5)
        LoginFailure.objects.update(created_at=timezone.now() - timedelta(minutes=16))
        r = self.client.post('/login/', {'username': 'lock_clerk', 'password': 'Right-pass-123!'})
        self.assertEqual(r.status_code, 302)

    def test_api_login_is_locked_too(self):
        for _ in range(5):
            self.client.post('/api/auth/login/', {'username': 'lock_clerk', 'password': 'x'}, content_type='application/json')
        r = self.client.post('/api/auth/login/', {'username': 'lock_clerk', 'password': 'Right-pass-123!'}, content_type='application/json')
        self.assertEqual(r.status_code, 400)


@override_settings(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class ElectionPartiesTests(TestCase):
    """Governorship tracks APC/PDP/NDC/ADC; Presidential tracks APC/NDC/ADC (SDP is dropped)."""

    @classmethod
    def setUpTestData(cls):
        lga = LocalGovernmentArea.objects.create(name='Jalingo', code='07')
        ward = Ward.objects.create(name='Barade', lga=lga)
        cls.pu = PollingUnit.objects.create(name='Barade School', ward=ward, registered_voters=500)
        mk = lambda a, n, c: PoliticalParty.objects.create(name=n, abbreviation=a, color=c)
        cls.p = {a: mk(a, n, c) for a, n, c in [
            ('APC', 'All Progressives Congress', '#3ba3e8'), ('PDP', 'Peoples Democratic Party', '#f23d0e'),
            ('NDC', 'NDC', '#7c3aed'), ('ADC', 'African Democratic Congress', '#489a11'),
            ('SDP', 'Social Democratic Party', '#bee6b0')]}
        cls.gov = Election.objects.get(slug='governorship')
        cls.pres = Election.objects.get(slug='presidential')
        cls.gov.parties.set([cls.p[a] for a in ('APC', 'PDP', 'NDC', 'ADC')])
        cls.pres.parties.set([cls.p[a] for a in ('APC', 'NDC', 'ADC')])
        cls.clerk = User.objects.create_user('pclerk', password='pw-123456!')
        cls.clerk.assigned_lgas.add(lga)

    def test_entry_form_shows_only_that_elections_parties(self):
        self.client.force_login(self.clerk)
        url = f'/dashboard/?pu={self.pu.id}&ward={self.pu.ward_id}&lga={self.pu.ward.lga_id}'
        gov = self.client.get(url + '&election=governorship').content.decode()
        pres = self.client.get(url + '&election=presidential').content.decode()
        for a in ('APC', 'PDP', 'NDC', 'ADC'):
            self.assertIn(f'name="party_{self.p[a].id}"', gov)
        self.assertNotIn(f'name="party_{self.p["SDP"].id}"', gov)
        self.assertNotIn(f'name="party_{self.p["PDP"].id}"', pres)
        self.assertNotIn(f'name="party_{self.p["SDP"].id}"', pres)
        self.assertIn(f'name="party_{self.p["NDC"].id}"', pres)

    def test_public_party_list_follows_the_election(self):
        def abbrs(election):
            r = self.client.get(f'/api/parties/?election={election}')
            data = r.json()
            return {x['abbreviation'] for x in (data['results'] if isinstance(data, dict) else data)}
        self.assertEqual(abbrs('governorship'), {'APC', 'PDP', 'NDC', 'ADC'})
        self.assertEqual(abbrs('presidential'), {'APC', 'NDC', 'ADC'})

    def test_election_with_no_parties_chosen_tracks_everyone(self):
        self.pres.parties.clear()
        self.assertEqual(self.pres.party_list().count(), 5)

    def test_setup_portal_adds_ndc_and_assigns_parties_once(self):
        from election.management.commands.setup_portal import Command
        PoliticalParty.objects.filter(abbreviation='NDC').delete()
        self.gov.parties.clear(); self.pres.parties.clear()
        Command().set_election_parties()
        self.assertTrue(PoliticalParty.objects.filter(abbreviation='NDC').exists())
        self.assertEqual(set(self.gov.parties.values_list('abbreviation', flat=True)), {'APC', 'PDP', 'NDC', 'ADC'})
        self.assertEqual(set(self.pres.parties.values_list('abbreviation', flat=True)), {'APC', 'NDC', 'ADC'})
        self.pres.parties.set(PoliticalParty.objects.filter(abbreviation='APC'))   # an admin's later choice
        Command().set_election_parties()
        self.assertEqual(list(self.pres.parties.values_list('abbreviation', flat=True)), ['APC'])


@override_settings(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class PartyElectionsPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user('chief2', password='pw-123456!', role=User.ADMIN)
        cls.apc = PoliticalParty.objects.create(name='All Progressives Congress', abbreviation='APC', color='#3ba3e8')
        cls.lp = PoliticalParty.objects.create(name='Labour Party', abbreviation='LP', color='#ff0000')
        cls.gov = Election.objects.get(slug='governorship')
        cls.pres = Election.objects.get(slug='presidential')
        cls.gov.parties.set([cls.apc, cls.lp])
        cls.pres.parties.set([cls.apc])

    def test_add_party_to_chosen_elections(self):
        self.client.force_login(self.admin)
        self.client.post('/dashboard/parties/', {'action': 'create', 'name': 'NDC', 'abbreviation': 'ndc',
                                                 'color': '#7c3aed', 'elections_shown': '1', 'elections': ['presidential']})
        ndc = PoliticalParty.objects.get(abbreviation='NDC')
        self.assertEqual(list(ndc.elections.values_list('slug', flat=True)), ['presidential'])

    def test_update_moves_party_between_elections(self):
        self.client.force_login(self.admin)
        self.client.post('/dashboard/parties/', {'action': 'update', 'party': self.lp.id, 'name': 'Labour Party',
                                                 'abbreviation': 'LP', 'color': '#ff0000',
                                                 'elections_shown': '1', 'elections': ['governorship', 'presidential']})
        self.assertEqual(set(self.lp.elections.values_list('slug', flat=True)), {'governorship', 'presidential'})

    def test_an_election_cannot_lose_its_last_party(self):
        self.client.force_login(self.admin)
        self.client.post('/dashboard/parties/', {'action': 'update', 'party': self.apc.id, 'name': 'All Progressives Congress',
                                                 'abbreviation': 'APC', 'color': '#3ba3e8', 'elections_shown': '1', 'elections': ['governorship']})
        self.assertIn(self.pres, self.apc.elections.all())     # unchanged: Presidential would have been left empty

    def test_page_shows_the_election_boxes(self):
        self.client.force_login(self.admin)
        r = self.client.get('/dashboard/parties/')
        self.assertContains(r, 'Tracked in')
        self.assertContains(r, 'value="presidential"')


def _jpeg(size=(900, 1200), color=(200, 30, 30)):
    import io
    from PIL import Image
    out = io.BytesIO()
    Image.new('RGB', size, color).save(out, 'JPEG')
    out.seek(0)
    out.name = 'form.jpg'
    return out


@override_settings(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class WardSheetTests(TestCase):
    """EC8B ward-form photos: uploaded in Ward Override mode, stored in Blob, served only to those allowed."""

    @classmethod
    def setUpTestData(cls):
        cls.jal = LocalGovernmentArea.objects.create(name='Jalingo', code='07')
        cls.wuk = LocalGovernmentArea.objects.create(name='Wukari', code='16')
        cls.ward = Ward.objects.create(name='Barade', lga=cls.jal)
        cls.ward_w = Ward.objects.create(name='Puje', lga=cls.wuk)
        cls.admin = User.objects.create_user('ad', password='pw-123456!', role=User.ADMIN)
        cls.clerk = User.objects.create_user('ck', password='pw-123456!')
        cls.clerk.assigned_lgas.add(cls.jal)
        cls.other = User.objects.create_user('ck2', password='pw-123456!')
        cls.other.assigned_lgas.add(cls.wuk)
        cls.gov = Election.objects.get(slug='governorship')

    def setUp(self):
        from unittest import mock
        self.store = mock.patch('election.blobstore.store', side_effect=lambda p, d: (f'https://x.public.blob.vercel-storage.com/{p}-abc', p + '-abc'))
        self.fetch = mock.patch('election.blobstore.fetch', return_value=b'JPEGBYTES')
        self.remove = mock.patch('election.blobstore.remove')
        self.m_store, self.m_fetch, self.m_remove = self.store.start(), self.fetch.start(), self.remove.start()
        self.addCleanup(mock.patch.stopall)

    def upload(self, user, ward, **kw):
        self.client.force_login(user)
        data = {'action': 'upload_sheet', 'mode': 'ward', 'lga': ward.lga_id, 'ward': ward.id,
                'election': 'governorship', 'sheet': kw.get('photo') or _jpeg()}
        return self.client.post('/dashboard/', data)

    def test_clerk_uploads_a_photo_for_their_ward(self):
        r = self.upload(self.clerk, self.ward)
        self.assertEqual(r.status_code, 302)
        from election.models import WardSheet
        s = WardSheet.objects.get(election=self.gov, ward=self.ward)
        self.assertEqual(s.uploaded_by, self.clerk)
        self.assertIn('ec8b/governorship/ward-', self.m_store.call_args[0][0])
        self.assertGreater(s.size, 0)

    def test_uploading_again_replaces_and_deletes_the_old_blob(self):
        self.upload(self.clerk, self.ward)
        self.m_store.side_effect = lambda p, d: ('https://x.public.blob.vercel-storage.com/new', p + '-new')
        self.upload(self.clerk, self.ward)
        from election.models import WardSheet
        self.assertEqual(WardSheet.objects.filter(ward=self.ward).count(), 1)
        self.m_remove.assert_called_once()

    def test_not_a_picture_is_refused(self):
        import io
        bad = io.BytesIO(b'not an image'); bad.name = 'x.jpg'
        self.upload(self.clerk, self.ward, photo=bad)
        from election.models import WardSheet
        self.assertFalse(WardSheet.objects.exists())

    def test_clerk_cannot_upload_for_another_lga(self):
        self.client.force_login(self.clerk)
        self.client.post('/dashboard/', {'action': 'upload_sheet', 'mode': 'ward', 'lga': self.wuk.id,
                                         'ward': self.ward_w.id, 'election': 'governorship', 'sheet': _jpeg()})
        from election.models import WardSheet
        self.assertFalse(WardSheet.objects.filter(ward=self.ward_w).exists())

    def test_photo_is_served_only_to_admin_and_assigned_clerk(self):
        self.upload(self.clerk, self.ward)
        url = f'/sheet/governorship/{self.ward.id}/'
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)               # not signed in -> login
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)               # clerk of another LGA
        self.client.force_login(self.clerk)
        r = self.client.get(url)
        self.assertEqual((r.status_code, r['Content-Type']), (200, 'image/jpeg'))
        self.assertIn('no-store', r['Cache-Control'])
        self.assertEqual(r.content, b'JPEGBYTES')
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_blob_address_never_appears_on_pages(self):
        self.upload(self.clerk, self.ward)
        r = self.client.get(f'/dashboard/?mode=ward&lga={self.jal.id}&ward={self.ward.id}&election=governorship')
        self.assertContains(r, 'Uploaded')
        self.assertNotContains(r, 'blob.vercel-storage.com')
        self.client.force_login(self.admin)
        r = self.client.get('/dashboard/sheets/')
        self.assertNotContains(r, 'blob.vercel-storage.com')

    def test_admin_list_shows_uploaded_and_missing(self):
        self.upload(self.clerk, self.ward)
        self.client.force_login(self.admin)
        r = self.client.get('/dashboard/sheets/?election=governorship')
        self.assertContains(r, '1<span class="text-lg font-semibold text-slate-400"> / 2')
        self.assertContains(r, 'Missing')
        r = self.client.get('/dashboard/sheets/?election=presidential')    # other election: nothing yet
        self.assertContains(r, '0<span class="text-lg font-semibold text-slate-400"> / 2')
        self.client.force_login(self.clerk)
        self.assertNotEqual(self.client.get('/dashboard/sheets/').status_code, 200)

    def test_storage_not_set_up_is_a_friendly_error(self):
        from unittest import mock
        import os
        mock.patch.stopall()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('BLOB_READ_WRITE_TOKEN', None)
            self.client.force_login(self.clerk)
            r = self.client.post('/dashboard/', {'action': 'upload_sheet', 'mode': 'ward', 'lga': self.jal.id,
                                                 'ward': self.ward.id, 'election': 'governorship', 'sheet': _jpeg()},
                                 follow=True)
        self.assertContains(r, 'not set up')


@override_settings(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class SplitProjectorTests(TestCase):
    """Four TVs: /present/wall/?screen=1..4 shows 4 LGAs each at once; /present/ is unchanged."""

    @classmethod
    def setUpTestData(cls):
        cls.names = [f'Lga {i:02d}' for i in range(1, 17)]
        for i, n in enumerate(cls.names, 1):
            lga = LocalGovernmentArea.objects.create(name=n, code=f'{i:02d}')
            PollingUnit.objects.create(name=f'{n} school', ward=Ward.objects.create(name=f'{n} ward', lga=lga))
        apc = PoliticalParty.objects.create(name='All Progressives Congress', abbreviation='APC', color='#264b5e')
        ElectionResult.objects.create(polling_unit=PollingUnit.objects.get(name='Lga 14 school'), party=apc, votes=77)

    def shown(self, r):
        return [n for n in self.names if f'>{n}</h2>' in r.content.decode()]

    def test_screens_split_4_4_4_4(self):
        for n in range(4):
            self.assertEqual(self.shown(self.client.get(f'/present/wall/?screen={n + 1}')), self.names[n * 4:n * 4 + 4])
        r = self.client.get('/present/wall/?screen=4')
        self.assertContains(r, 'Screen 4 of 4')
        self.assertContains(r, '77')

    def test_custom_split_and_picker(self):
        self.assertEqual(self.shown(self.client.get('/present/wall/?screen=2&split=8,8')), self.names[8:])
        Election.objects.get_or_create(slug='presidential', defaults={'name': 'Presidential'})
        r = self.client.get('/present/wall/')
        self.assertContains(r, 'Screen 3')
        self.assertContains(r, 'election=governorship&amp;screen=1')
        self.assertContains(r, 'election=presidential&amp;screen=4')
        self.assertContains(r, 'testserver/ptv4')
        r = self.client.get('/present/wall/?screen=9')       # out of range -> the picker, not an error
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Open one link on each TV')

    def test_plain_projector_unchanged(self):
        r = self.client.get('/present/')
        self.assertContains(r, 'data-slide')
        self.assertNotContains(r, 'Screen 1 of')

    def test_ticker_only_shows_this_screens_lgas(self):
        apc = PoliticalParty.objects.get(abbreviation='APC')
        ElectionResult.objects.create(polling_unit=PollingUnit.objects.get(name='Lga 02 school'), party=apc, votes=5)
        r = self.client.get('/present/wall/?screen=1')
        self.assertContains(r, 'Lga 02 school')
        self.assertNotContains(r, 'Lga 14 school')
        self.assertContains(self.client.get('/present/wall/?screen=4'), 'Lga 14 school')

    def test_short_tv_links(self):
        self.assertRedirects(self.client.get('/tv2'), '/present/wall/?election=governorship&screen=2', fetch_redirect_response=False)
        self.assertRedirects(self.client.get('/ptv3/'), '/present/wall/?election=presidential&screen=3', fetch_redirect_response=False)


@override_settings(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class PublicCacheTests(TestCase):
    """Public live pages: one shared CDN copy for 10 s for anonymous viewers; never for signed-in people."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user('chief', password='pw-123456!', role=User.ADMIN)
        lga = LocalGovernmentArea.objects.create(name='Jalingo', code='07')
        PollingUnit.objects.create(name='Barade School', ward=Ward.objects.create(name='Barade', lga=lga))

    def test_anonymous_pages_are_shared_for_10_seconds(self):
        for url in ['/', '/present/', '/present/wall/?screen=1', '/present/wall/']:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertEqual(r['Cache-Control'], 'public, max-age=0, must-revalidate', url)
            self.assertIn('max-age=10', r['Vercel-CDN-Cache-Control'], url)
            self.assertNotIn('Set-Cookie', str(r.cookies), url)

    def test_signed_in_pages_are_never_cached(self):
        self.client.login(username='chief', password='pw-123456!')
        r = self.client.get('/')
        self.assertContains(r, 'Dashboard')
        self.assertIn('no-cache', r['Cache-Control'])
        self.assertIn('private', r['Cache-Control'])
        self.assertFalse(r.has_header('Vercel-CDN-Cache-Control'))

    def test_dashboard_pages_stay_uncached(self):
        self.client.login(username='chief', password='pw-123456!')
        r = self.client.get('/dashboard/')
        self.assertFalse(r.has_header('Vercel-CDN-Cache-Control'))


@override_settings(ALLOWED_HOSTS=['testserver'])
class BigScreenLookTests(TestCase):
    """The projector and TV design: tidy names, readable colours, every LGA on the map."""

    def test_names_have_matching_capitals(self):
        from web.templatetags.portal import nice
        self.assertEqual(nice('KARIM LAMIDO'), 'Karim Lamido')
        self.assertEqual(nice('Ardo-kola'), 'Ardo-Kola')
        self.assertEqual(nice("KARIM 'A'"), "Karim 'A'")
        self.assertEqual(nice('SARKIN DUTSE II'), 'Sarkin Dutse II')
        self.assertEqual(nice(None), '')

    def test_text_on_a_party_colour_can_be_read(self):
        from web.templatetags.portal import ink
        self.assertEqual(ink('#7c3aed'), '#ffffff')
        self.assertEqual(ink('#F23D0E'), '#ffffff')
        self.assertEqual(ink('#3ba3e8'), '#04170e')
        self.assertEqual(ink('#bee6b0'), '#04170e')
        self.assertEqual(ink(''), '#ffffff')

    def test_empty_projector_and_wall_open(self):
        for url in ('/present/', '/present/?election=presidential', '/present/wall/?screen=1'):
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertIn(r.status_code, (200, 302))
                self.assertNotContains(r, '{#')
        self.assertContains(self.client.get('/present/'), 'Waiting for the first result')

    def test_ties_and_missing_results_are_not_called_a_lead(self):
        a = {'abbr': 'APC', 'color': '#3ba3e8', 'votes': 10}
        won = services.lgas_won([
            {'winner': a, 'lead': 4, 'total': 16}, {'winner': a, 'lead': 0, 'total': 20},
            {'winner': None, 'lead': 0, 'total': 0}])
        self.assertEqual(won['parties'], [{'abbr': 'APC', 'color': '#3ba3e8', 'n': 1}])
        self.assertEqual((won['tied'], won['waiting']), (1, 1))

    def test_projector_map_knows_every_lga(self):
        names = [s['name'] for s in services.lga_shapes([])['shapes']]
        self.assertEqual(len(names), 16)
        shapes = services.lga_shapes([{'name': n.upper()} for n in names])['shapes']
        self.assertTrue(all(s['lga'] for s in shapes))

    def test_reports_from_another_day_show_their_date(self):
        from datetime import datetime, timezone as tz
        from unittest.mock import patch
        from web.templatetags.portal import day_time
        # 23:30 UTC on the 4th is already 00:30 on the 5th in Nigeria.
        with patch('django.utils.timezone.now', return_value=datetime(2026, 12, 4, 23, 30, tzinfo=tz.utc)):
            self.assertEqual(day_time(datetime(2026, 12, 4, 23, 10, tzinfo=tz.utc)), '00:10')
            self.assertEqual(day_time(datetime(2026, 12, 4, 10, 34, tzinfo=tz.utc)), '4 Dec, 11:34')
        self.assertEqual(day_time(None), '')

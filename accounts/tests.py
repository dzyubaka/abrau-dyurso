from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, APITestCase
from rest_framework.views import APIView

User = get_user_model()


class AuthAPITests(APITestCase):
    def setUp(self):
        self.password = 'Sup3r-Secret-Passw0rd'
        self.user = User.objects.create_user(
            username='alice',
            email='alice@example.com',
            password=self.password,
        )

    def login(self, username=None):
        return self.client.post(
            reverse('login'),
            {'username': username or self.user.username, 'password': self.password},
        )

    def test_register_creates_user_and_returns_tokens(self):
        response = self.client.post(
            reverse('register'),
            {
                'username': 'bob',
                'email': 'bob@example.com',
                'password': 'An0ther-Secret-Passw0rd',
            },
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['user']['username'], 'bob')
        self.assertIn('access', response.data['tokens'])
        self.assertIn('refresh', response.data['tokens'])
        self.assertTrue(User.objects.filter(username='bob').exists())

    def test_register_accepts_missing_and_empty_email(self):
        for data in ({'username': 'bob'}, {'username': 'carol', 'email': ''}):
            with self.subTest(data=data):
                response = self.client.post(
                    reverse('register'), {**data, 'password': self.password}, format='json',
                )
                self.assertEqual(response.status_code, status.HTTP_201_CREATED)
                self.assertEqual(response.data['user']['email'], '')

    def test_register_rejects_duplicate_email(self):
        response = self.client.post(
            reverse('register'),
            {
                'username': 'alice2',
                'email': 'ALICE@example.com',
                'password': 'An0ther-Secret-Passw0rd',
            },
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.data['code'], 'DUPLICATE_KEY')
        self.assertEqual(response.data['details'][0]['field'], 'email')

    def test_register_rejects_duplicate_username(self):
        response = self.client.post(reverse('register'), {
            'username': 'alice', 'email': 'new@example.com', 'password': self.password,
        })
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.data['code'], 'DUPLICATE_KEY')
        self.assertEqual(response.data['details'][0]['field'], 'username')

    def test_register_rejects_weak_password(self):
        for password in ('123', ' ' * 12):
            with self.subTest(password=password):
                response = self.client.post(
                    reverse('register'), {'username': 'bob', 'password': password}, format='json',
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(response.data['code'], 'VALIDATION_ERROR')
                self.assertEqual(response.data['details'][0]['field'], 'password')

    def test_register_checks_password_against_user_attributes(self):
        data = {'username': 'VineyardPilot73', 'email': 'LabManager96@example.com'}
        for password in (data['username'], 'LabManager96'):
            with self.subTest(password=password):
                response = self.client.post(
                    reverse('register'), {**data, 'password': password}, format='json',
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(response.data['details'][0]['field'], 'password')

    def test_register_and_login_preserve_password_spaces(self):
        data = {'username': 'bob', 'password': f' {self.password} '}
        response = self.client.post(reverse('register'), data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(self.client.post(reverse('login'), data, format='json').status_code, 200)
        self.assertEqual(self.login(username='bob').status_code, 401)

    def test_login_returns_token_pair(self):
        response = self.login()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('access', response.data)
        self.assertIn('refresh', response.data)

    def test_login_with_wrong_password_fails(self):
        response = self.client.post(
            reverse('login'),
            {'username': self.user.username, 'password': 'wrong'},
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(response.data['code'], 'AUTHENTICATION_FAILED')

    def test_inactive_user_cannot_log_in(self):
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])
        self.assertEqual(self.login().status_code, status.HTTP_401_UNAUTHORIZED)

    def test_refresh_rotates_tokens_and_rejects_reuse(self):
        original = self.login().data
        url = reverse('token_refresh')
        response = self.client.post(url, {'refresh': original['refresh']})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        reused = self.client.post(url, {'refresh': original['refresh']})
        self.assertEqual(reused.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(reused.data['code'], 'INVALID_TOKEN')
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        self.assertEqual(self.client.get(reverse('me')).status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.post(url, {'refresh': response.data['refresh']}).status_code, 200)

    def test_me_requires_authentication(self):
        response = self.client.get(reverse('me'))

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(response.data['code'], 'NOT_AUTHENTICATED')
        self.assertEqual(response.data['details'], [])
        self.assertIn('Bearer', response['WWW-Authenticate'])

    def test_me_returns_current_user(self):
        access = self.login().data['access']
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')

        response = self.client.get(reverse('me'))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['username'], self.user.username)

    def test_logout_blacklists_refresh_token(self):
        tokens = self.login().data
        refresh = tokens['refresh']
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

        response = self.client.post(reverse('logout'), {'refresh': refresh})

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        self.client.credentials()
        refresh_response = self.client.post(reverse('token_refresh'), {'refresh': refresh})
        self.assertEqual(refresh_response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(refresh_response.data['code'], 'INVALID_TOKEN')
        verify = self.client.post(reverse('token_verify'), {'token': refresh})
        self.assertEqual(verify.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(verify.data['code'], 'INVALID_TOKEN')

    def test_logout_without_refresh_token_fails(self):
        self.client.force_authenticate(self.user)

        response = self.client.post(reverse('logout'), {})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data['code'], 'VALIDATION_ERROR')
        self.assertEqual(response.data['details'][0]['field'], 'refresh')

    def test_logout_invalid_refresh_token(self):
        self.client.force_authenticate(self.user)
        response = self.client.post(reverse('logout'), {'refresh': 'invalid'})
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(response.data['code'], 'INVALID_TOKEN')

    def test_default_access_requires_permission_for_each_method(self):
        class ExampleView(APIView):
            required_permissions = {'GET': 'auth.view_user'}

            def get(self, request):
                return Response()

            def post(self, request):
                return Response()

        view = ExampleView.as_view()
        anonymous = view(APIRequestFactory().get('/api/v1/example/'))
        self.assertEqual(anonymous.status_code, status.HTTP_401_UNAUTHORIZED)
        factory = APIRequestFactory(HTTP_AUTHORIZATION=f"Bearer {self.login().data['access']}")
        denied = view(factory.get('/api/v1/example/'))
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(denied.data['code'], 'PERMISSION_DENIED')

        self.user.user_permissions.add(Permission.objects.get(
            content_type__app_label='auth', codename='view_user',
        ))
        self.assertEqual(view(factory.get('/api/v1/example/')).status_code, 200)
        self.assertEqual(view(factory.post('/api/v1/example/')).status_code, 403)

    @override_settings(CORS_ALLOWED_ORIGINS=['http://localhost:5173'])
    def test_cors_preflight_allows_frontend_origin(self):
        response = self.client.options(
            reverse('login'),
            HTTP_ORIGIN='http://localhost:5173',
            HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.headers.get('Access-Control-Allow-Origin'),
            'http://localhost:5173',
        )

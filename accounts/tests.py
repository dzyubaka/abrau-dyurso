from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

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
        response = self.client.post(
            reverse('register'),
            {'username': 'bob', 'email': 'bob@example.com', 'password': '123'},
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data['code'], 'VALIDATION_ERROR')
        self.assertEqual(response.data['details'][0]['field'], 'password')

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
        refresh = self.login().data['refresh']
        self.client.force_authenticate(self.user)

        response = self.client.post(reverse('logout'), {'refresh': refresh})

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        self.client.force_authenticate(None)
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

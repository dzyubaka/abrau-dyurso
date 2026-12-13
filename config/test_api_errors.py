from unittest.mock import patch

from django.urls import reverse
from rest_framework.exceptions import PermissionDenied, Throttled, ValidationError
from rest_framework.test import APISimpleTestCase
from rest_framework_simplejwt.views import TokenObtainPairView

from .api_errors import BusinessError


class APIErrorTests(APISimpleTestCase):
    def test_invalid_fields(self):
        response = self.client.post(reverse('login'), {}, format='json')
        self.assertEqual(response.status_code, 400)
        error = response.json()
        self.assertEqual(set(error), {'code', 'message', 'details'})
        self.assertEqual(error['code'], 'VALIDATION_ERROR')
        self.assertEqual({item['field'] for item in error['details']}, {'username', 'password'})
        for item in error['details']:
            self.assertEqual(set(item), {'field', 'message'})
            self.assertTrue(item['message'])

    def test_malformed_json(self):
        response = self.client.post(reverse('login'), '{', content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['code'], 'BAD_REQUEST')

    def test_nested_and_general_validation_errors(self):
        error = ValidationError({
            'items': [{'quantity': ['Проверьте количество.']}],
            'non_field_errors': ['Проверьте состав партии.'],
        })
        with patch.object(TokenObtainPairView, 'post', side_effect=error):
            response = self.client.post(reverse('login'))
        self.assertEqual(response.json(), {
            'code': 'VALIDATION_ERROR',
            'message': 'Проверьте состав партии.',
            'details': [{'field': 'items[0].quantity', 'message': 'Проверьте количество.'}],
        })

    def test_unknown_api_route(self):
        response = self.client.get('/api/unknown/')
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()['code'], 'NOT_FOUND')

    def test_disallowed_method(self):
        response = self.client.get(reverse('login'))
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.json()['code'], 'METHOD_NOT_ALLOWED')
        self.assertIn('POST', response['Allow'])

    def test_general_errors(self):
        for exc, status, code in [
            (PermissionDenied(), 403, 'PERMISSION_DENIED'),
            (BusinessError('BATCH_ON_HOLD', 'Партия удержана.'), 409, 'BATCH_ON_HOLD'),
            (Throttled(wait=30), 429, 'THROTTLED'),
        ]:
            with self.subTest(code=code), patch.object(TokenObtainPairView, 'post', side_effect=exc):
                response = self.client.post(reverse('login'))
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json()['code'], code)
                self.assertEqual(response.json()['details'], [])
                if status == 429:
                    self.assertEqual(response['Retry-After'], '30')

    def test_internal_error_hides_exception(self):
        self.client.raise_request_exception = False
        with patch.object(TokenObtainPairView, 'post', side_effect=RuntimeError('sensitive')):
            response = self.client.post(reverse('login'))
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()['code'], 'INTERNAL_ERROR')
        self.assertNotIn(b'sensitive', response.content)

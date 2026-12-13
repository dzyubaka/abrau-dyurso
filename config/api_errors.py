from django.http import JsonResponse
from django.utils import translation
from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.views import exception_handler
from rest_framework_simplejwt.exceptions import InvalidToken


ERRORS = {
    400: ('BAD_REQUEST', 'Некорректный запрос.'),
    401: ('AUTHENTICATION_FAILED', 'Не удалось подтвердить учётные данные.'),
    403: ('PERMISSION_DENIED', 'Недостаточно прав.'),
    404: ('NOT_FOUND', 'Ресурс не найден.'),
    405: ('METHOD_NOT_ALLOWED', 'Метод не поддерживается.'),
    406: ('NOT_ACCEPTABLE', 'Запрошенный формат ответа не поддерживается.'),
    409: ('CONFLICT', 'Операция недоступна в текущем состоянии.'),
    415: ('UNSUPPORTED_MEDIA_TYPE', 'Формат тела запроса не поддерживается.'),
    429: ('THROTTLED', 'Слишком много запросов.'),
    500: ('INTERNAL_ERROR', 'Внутренняя ошибка сервера.'),
    503: ('SERVICE_UNAVAILABLE', 'Сервис временно недоступен.'),
}


class BusinessError(exceptions.APIException):
    status_code = 409

    def __init__(self, code, message):
        super().__init__(detail=message, code=code)


def _validation_errors(errors, path=''):
    if isinstance(errors, dict):
        for field, value in errors.items():
            name = path if field == api_settings.NON_FIELD_ERRORS_KEY else f'{path}.{field}'.lstrip('.')
            yield from _validation_errors(value, name)
    elif isinstance(errors, list):
        for index, value in enumerate(errors):
            name = f'{path}[{index}]' if isinstance(value, (dict, list)) else path
            yield from _validation_errors(value, name)
    else:
        yield path, errors


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None

    code, message = ERRORS.get(response.status_code, ERRORS[500])
    details = []
    if isinstance(exc, exceptions.ValidationError):
        errors = list(_validation_errors(exc.detail))
        if any(error.code == 'unique' for _, error in errors):
            response.status_code = 409
            code, message = 'DUPLICATE_KEY', 'Запись с такими данными уже существует.'
        else:
            code, message = 'VALIDATION_ERROR', 'Проверьте заполнение полей.'
        details = [{'field': field, 'message': str(error)} for field, error in errors if field]
        general = [str(error) for field, error in errors if not field]
        if general:
            message = ' '.join(general)
    elif isinstance(exc, exceptions.NotAuthenticated):
        code, message = 'NOT_AUTHENTICATED', 'Требуется авторизация.'
    elif isinstance(exc, InvalidToken):
        code, message = 'INVALID_TOKEN', 'Токен недействителен или просрочен.'
    elif isinstance(exc, BusinessError):
        code, message = exc.detail.code, str(exc.detail)

    response.data = {'code': code, 'message': message, 'details': details}
    return response


def api_error_middleware(get_response):
    """Ошибки самого Django, включая неизвестный маршрут и необработанное исключение."""
    def middleware(request):
        if not request.path_info.startswith('/api/'):
            return get_response(request)
        with translation.override('ru'):
            response = get_response(request)
        if isinstance(response, Response) or response.status_code not in ERRORS:
            return response
        code, message = ERRORS[response.status_code]
        return JsonResponse(
            {'code': code, 'message': message, 'details': []},
            status=response.status_code,
        )

    return middleware

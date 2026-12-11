from django.conf import settings


def platform(request):
    return {'allow_registration': settings.ALLOW_REGISTRATION}

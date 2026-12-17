from django.http import HttpResponse


def manifest(request):
    return HttpResponse("{}", content_type="application/manifest+json")


def service_worker(request):
    return HttpResponse("// service worker placeholder\n", content_type="application/javascript")

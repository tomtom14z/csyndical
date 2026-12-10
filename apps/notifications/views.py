import json

from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import services
from .models import Abonnement, Notification


@require_POST
def abonner(request):
    try:
        donnees = json.loads(request.body)
        services.abonner(request.user, donnees, request.headers.get("User-Agent", ""))
    except (ValueError, KeyError, AttributeError):
        return HttpResponseBadRequest("Abonnement incomplet")
    return JsonResponse({"ok": True})


@require_POST
def desabonner(request):
    try:
        endpoint = json.loads(request.body).get("endpoint", "")
    except ValueError:
        return HttpResponseBadRequest()
    Abonnement.objects.filter(membre=request.user, endpoint=endpoint).update(actif=False)
    return JsonResponse({"ok": True})


def ouverte(request, pk):
    n = get_object_or_404(Notification, pk=pk, membre=request.user)
    if not n.ouverte_le:
        n.ouverte_le = timezone.now()
        n.save(update_fields=["ouverte_le"])
    url = n.url if url_has_allowed_host_and_scheme(n.url, allowed_hosts={request.get_host()}) else "/"
    return redirect(url)

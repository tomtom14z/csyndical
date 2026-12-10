from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import Membre
from apps.residence.emails import programmer
from apps.residence.models import Journal

from .models import Contrat, Prix, ajouter_mois


def enregistrer_prix(contrat, ancien):
    if contrat.montant_annuel is not None and contrat.montant_annuel != ancien:
        Prix.objects.create(contrat=contrat, depuis=timezone.localdate(), montant_annuel=contrat.montant_annuel,
                            note="" if ancien is None else f"avant : {ancien} €")


def hausse(contrat):
    """Hausse en % depuis le prix précédent, ou None."""
    prix = list(contrat.prix.all()[:2])
    if len(prix) == 2 and prix[1].montant_annuel:
        return round((prix[0].montant_annuel - prix[1].montant_annuel) * 100 / prix[1].montant_annuel, 1)
    return None


def alertes_contrats():
    """Tâche quotidienne : prévient les membres 90 puis 30 jours avant la date limite pour résilier,
    et fait avancer les contrats reconduits."""
    aujourd_hui = timezone.localdate()
    for c in Contrat.objects.filter(actif=True):
        if c.echeance < aujourd_hui and c.reconduction_tacite:
            while c.echeance < aujourd_hui:
                c.echeance = ajouter_mois(c.echeance, c.duree_mois)
            c.alerte_90j = c.alerte_30j = False
            c.save(update_fields=["echeance", "alerte_90j", "alerte_30j"])
            Journal.noter(None, "contrat_reconduit", f"{c} jusqu'au {c.echeance:%d/%m/%Y}")
            continue
        restant = (c.limite_resiliation - aujourd_hui).days
        if restant < 0 or restant > 90 or c.alerte_30j or (restant > 30 and c.alerte_90j):
            continue
        for m in Membre.objects.filter(is_active=True, est_assistant=False):
            programmer(m, f"Contrat « {c} » : décider avant le {c.limite_resiliation:%d/%m/%Y}", "reunion_info",
                       {"texte": (f"le contrat « {c} » se renouvelle tout seul le {c.echeance:%d/%m/%Y}. Pour le "
                                  f"changer ou le résilier, il faut agir avant le {c.limite_resiliation:%d/%m/%Y}."
                                  if c.reconduction_tacite else
                                  f"le contrat « {c} » se termine le {c.echeance:%d/%m/%Y}. Pour le renouveler ou en "
                                  f"choisir un autre, il faut agir avant le {c.limite_resiliation:%d/%m/%Y}."),
                        "url": c.get_absolute_url(), "libelle": "Voir le contrat"})
        c.alerte_90j = True
        c.alerte_30j = restant <= 30
        c.save(update_fields=["alerte_90j", "alerte_30j"])

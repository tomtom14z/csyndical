from django.db import migrations


def remplir(apps, schema_editor):
    from apps.suivi.models import MODELES

    Dossier = apps.get_model("discussions", "Dossier")
    Attendu = apps.get_model("suivi", "Attendu")
    for d in Dossier.objects.filter(phases=[]):
        etapes = MODELES.get(d.modele, MODELES["autre"])
        d.phases = [{"nom": e["nom"], "decision": bool(e.get("decision"))} for e in etapes]
        d.save(update_fields=["phases"])
        for i, e in enumerate(etapes):
            for texte in e["attendus"]:
                Attendu.objects.create(dossier=d, phase=i, texte=texte)


class Migration(migrations.Migration):
    dependencies = [("suivi", "0001_initial"), ("discussions", "0002_dossier_echeance_dossier_phase_dossier_phases_and_more")]
    operations = [migrations.RunPython(remplir, migrations.RunPython.noop)]

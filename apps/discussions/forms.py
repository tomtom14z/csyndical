from django import forms
from django.conf import settings

from .models import Discussion, Dossier


class NouvelleDiscussionForm(forms.Form):
    titre = forms.CharField(label="Sujet", max_length=160)
    dossier = forms.ModelChoiceField(label="Dossier", queryset=Dossier.objects.filter(archive=False),
                                     required=False, empty_label="Choisir un dossier")
    nouveau_dossier = forms.CharField(label="Ou créer un nouveau dossier", max_length=120, required=False)
    texte = forms.CharField(label="Votre message", widget=forms.Textarea(attrs={"rows": 5}))

    def clean(self):
        data = super().clean()
        if not data.get("dossier") and not data.get("nouveau_dossier", "").strip():
            raise forms.ValidationError("Choisissez un dossier, ou donnez un nom au nouveau dossier.")
        return data


def verifier_pieces(fichiers):
    for f in fichiers:
        if f.size > settings.TAILLE_MAX_PIECE_JOINTE:
            mo = settings.TAILLE_MAX_PIECE_JOINTE // (1024 * 1024)
            raise forms.ValidationError(f"« {f.name} » est trop lourd (maximum {mo} Mo).")
    return fichiers


class DiscussionForm(forms.ModelForm):
    class Meta:
        model = Discussion
        fields = ["titre", "dossier", "statut", "etiquettes"]

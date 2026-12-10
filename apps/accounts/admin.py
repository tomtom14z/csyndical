from django.contrib import admin

from apps.residence.models import Journal

from .models import Membre


@admin.register(Membre)
class MembreAdmin(admin.ModelAdmin):
    list_display = ("nom_complet", "email", "est_president", "est_porte_parole", "est_admin_technique", "is_active")
    list_filter = ("is_active", "est_president", "est_porte_parole", "est_admin_technique")
    search_fields = ("prenom", "nom", "email")
    fieldsets = (
        (None, {"fields": ("prenom", "nom", "email", "telephone", "is_active")}),
        ("Rôles", {"fields": ("est_president", "est_porte_parole", "porte_parole_depuis", "est_admin_technique")}),
        ("Préférences", {"fields": ("affichage", "taille_texte", "notif_canal", "notif_frequence")}),
    )

    def save_model(self, request, obj, form, change):
        if not change:
            obj.set_unusable_password()
        super().save_model(request, obj, form, change)
        Journal.noter(request.user, "membre_modifie" if change else "membre_ajoute",
                      f"{obj.email} : {', '.join(form.changed_data)}")

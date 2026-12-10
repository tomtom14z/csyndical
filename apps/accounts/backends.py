from django.contrib.auth.backends import BaseBackend

from .models import JetonConnexion, Membre


class LienMagiqueBackend(BaseBackend):
    """Connexion sans mot de passe : lien reçu par email, ou code à 6 chiffres."""

    def authenticate(self, request, jeton=None, email=None, code=None, **kwargs):
        obj = None
        if jeton:
            obj = JetonConnexion.depuis_jeton(jeton)
        elif email and code:
            membre = Membre.objects.filter(email__iexact=email.strip(), is_active=True).first()
            if membre:
                obj = JetonConnexion.depuis_code(membre, code)
        if obj is None or not obj.membre.is_active:
            return None
        obj.consommer()
        return obj.membre

    def get_user(self, user_id):
        return Membre.objects.filter(pk=user_id, is_active=True).first()

    def has_perm(self, user_obj, perm, obj=None):
        # Les administrateurs techniques gèrent tout dans l'interface d'administration.
        return user_obj.is_active and user_obj.est_admin_technique

    def has_module_perms(self, user_obj, app_label):
        return user_obj.is_active and user_obj.est_admin_technique

from django.contrib import admin

from .models import Coproprietaire

admin.site.register(Coproprietaire, list_display=("nom", "email", "lot", "desinscrit_le"), search_fields=("nom", "email"))

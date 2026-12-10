import re

from django import template
from django.utils.html import escape, urlize
from django.utils.safestring import mark_safe

register = template.Library()

GRAS = re.compile(r"\*\*(.+?)\*\*")
MENTION = re.compile(r"(^|\s)@([\wÀ-ÿ-]+)")


@register.filter
def mise_en_forme(texte):
    """Mise en forme simple : **gras**, listes « - », liens cliquables, @mentions."""
    blocs, liste = [], []

    def vider_liste():
        if liste:
            blocs.append("<ul>" + "".join(f"<li>{x}</li>" for x in liste) + "</ul>")
            liste.clear()

    for ligne in texte.splitlines():
        html = urlize(escape(ligne), nofollow=True, autoescape=False)
        html = GRAS.sub(r"<strong>\1</strong>", html)
        html = MENTION.sub(r"\1<strong>@\2</strong>", html)
        if ligne.lstrip().startswith(("- ", "• ")):
            liste.append(html.lstrip()[2:])
            continue
        vider_liste()
        blocs.append(f"<p>{html}</p>" if ligne.strip() else "")
    vider_liste()
    return mark_safe("".join(b for b in blocs if b))


@register.filter
def couleur(membre_id):
    couleurs = ["#1F4F7A", "#8A3F08", "#215737", "#6B2E6B", "#7A5A00", "#0E6170"]
    return couleurs[(membre_id or 0) % len(couleurs)]


@register.simple_tag
def reaction(message, membre, type_):
    rs = [r for r in message.reactions.all() if r.type == type_]
    return {"on": any(r.membre_id == membre.pk for r in rs), "n": len(rs)}

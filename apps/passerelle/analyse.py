"""Lecture d'un mail reçu : texte, nettoyage des citations et signatures, pièces jointes."""
import email
import re
from email import policy
from email.utils import getaddresses, parseaddr

DEBUT_CITATION = [
    re.compile(r"^\s*Le .{0,120}a écrit\s*:\s*$", re.I),
    re.compile(r"^\s*On .{0,120}wrote\s*:\s*$", re.I),
    re.compile(r"^\s*-{2,}\s*(Message d'origine|Original Message|Message transféré)", re.I),
    re.compile(r"^\s*(De|From)\s*:\s.+", re.I),
    re.compile(r"^\s*_{10,}\s*$"),
]
SIGNATURES = [
    re.compile(r"^\s*--\s*$"),
    re.compile(r"^\s*(Envoyé|Envoye) de mon (iPhone|iPad|Android|mobile|smartphone).*$", re.I),
    re.compile(r"^\s*Sent from my .*$", re.I),
    re.compile(r"^\s*Obtenir Outlook pour .*$", re.I),
]
QUESTION_RE = re.compile(r"\bQ-\d{4}-\d{3,}\b")
REPERE_RE = re.compile(r"\[CS-(\d+)\]")


def lire(octets):
    return email.message_from_bytes(octets, policy=policy.default)


def adresse(valeur):
    return parseaddr(str(valeur or ""))[1].lower()


def adresses(msg, *entetes):
    valeurs = [str(v) for h in entetes for v in (msg.get_all(h) or []) if str(v).strip()]
    return [a.lower() for _, a in getaddresses(valeurs) if a]


def texte_brut(msg):
    corps = msg.get_body(preferencelist=("plain", "html"))
    if corps is None:
        return ""
    contenu = corps.get_content()
    if corps.get_content_type() == "text/html":
        contenu = re.sub(r"<(br|/p|/div)[^>]*>", "\n", contenu, flags=re.I)
        contenu = re.sub(r"<blockquote.*", "", contenu, flags=re.I | re.S)
        contenu = re.sub(r"<[^>]+>", "", contenu)
        import html
        contenu = html.unescape(contenu)
    return contenu


def nettoyer(texte):
    """Garde la réponse, enlève la citation du message précédent et la signature."""
    lignes = []
    for ligne in texte.replace("\r\n", "\n").split("\n"):
        if any(r.match(ligne) for r in DEBUT_CITATION) or any(r.match(ligne) for r in SIGNATURES):
            break
        if ligne.lstrip().startswith(">"):
            continue
        lignes.append(ligne.rstrip())
    resultat = "\n".join(lignes).strip()
    return re.sub(r"\n{3,}", "\n\n", resultat)


def pieces_jointes(msg):
    for part in msg.iter_attachments():
        nom = part.get_filename() or "piece-jointe"
        donnees = part.get_payload(decode=True) or b""
        if donnees:
            yield nom, part.get_content_type(), donnees


def ressemble_a_un_avis(texte):
    court = texte.strip().lower()
    return len(court) < 120 and bool(re.search(
        r"\b(d'accord|d’accord|ok|je suis pour|je vote|je m'oppose|je m’oppose|contre|oui|non)\b", court))

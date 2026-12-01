#  Copyright (c) 2019-2021 Ivan LUCAS.
#  Noethysweb, application de gestion multi-activités.
#  Distribué sous licence GNU GPL.

"""
Création idempotente des groupes d'utilisateurs et de leurs permissions,
à partir d'un fichier JSON de configuration.

Usage :
    python manage.py init_instance                     # utilise <BASE_DIR>/init/groupes.json
    python manage.py init_instance --fichier /chemin/vers/groupes.json

Format du fichier JSON :

    {
        "groupes": {
            "nom du groupe": ["permission1", "prefixe*", "*"],
            ...
        }
    }

Chaque permission est exprimée par son libellé tel qu'affiché dans l'admin :
  - nom de la permission : "Individus | Liste des familles"
  - ou libellé complet : "core | utilisateur | Individus | Liste des familles"
  - le joker "*" peut apparaître n'importe où dans la spécification
    (ex: "Fiche famille | *", "* | Liste des familles")
  - "*" seul : toutes les permissions existantes

La commande est rejouable sans risque : les groupes sont créés si absents et
leurs permissions sont remplacées par la liste configurée (synchronisation).
"""

import json
import os
import re

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.models import Group, Permission

FICHIER_DEFAUT = os.path.join(settings.BASE_DIR, "init", "groupes.json")


def libelle_admin(permission):
    """ Libellé complet d'une permission tel qu'affiché dans l'admin Django,
    ex: "core | utilisateur | Individus | Liste des familles". """
    return str(permission)


def spec_vers_regex(spec):
    """ Convertit une specification contenant des jokers * en expression
    réguliere correspondant à la chaîne entière. """
    return re.compile("^%s$" % ".*".join(re.escape(part) for part in spec.split("*")))


def resoudre_permissions(specs):
    """ Résout des spécifications de permissions (libellés admin, jokers *)
    en liste de Permission. Retourne (permissions, specs_introuvables). """
    toutes = list(Permission.objects.select_related("content_type"))
    resultats = set()
    introuvables = []

    for spec in specs:
        if spec == "*":
            resultats.update(p.pk for p in toutes)
            continue

        motif = spec_vers_regex(spec) if "*" in spec else None

        def correspond(permission):
            candidats = (permission.name, libelle_admin(permission))
            if motif:
                return any(motif.match(c) for c in candidats)
            return spec in candidats

        trouves = [p for p in toutes if correspond(p)]
        if not trouves:
            introuvables.append(spec)
        resultats.update(p.pk for p in trouves)

    return Permission.objects.filter(pk__in=resultats), introuvables


def charger_groupes(chemin):
    """ Charge et valide le fichier JSON de configuration des groupes. """
    try:
        with open(chemin, encoding="utf-8") as fichier:
            config = json.load(fichier)
    except (OSError, ValueError) as exc:
        raise CommandError('Impossible de lire le fichier "%s" : %s' % (chemin, exc))

    groupes = config.get("groupes", config)
    if not isinstance(groupes, dict):
        raise CommandError('Le fichier "%s" doit contenir un objet "groupes"' % chemin)
    return groupes


class Command(BaseCommand):
    help = "Initialise les groupes d'utilisateurs et leurs permissions depuis le fichier JSON"

    def add_arguments(self, parser):
        parser.add_argument(
            "--fichier", "-f", default=FICHIER_DEFAUT,
            help="Chemin du fichier JSON de configuration (défaut : %(default)s)")

    def handle(self, *args, **kwargs):
        chemin = kwargs["fichier"]
        groupes = charger_groupes(chemin)
        self.stdout.write('Configuration chargée depuis "%s"' % chemin)

        for nom, specs in groupes.items():
            groupe, cree = Group.objects.get_or_create(name=nom)
            self.stdout.write('%s groupe "%s"' % ("Création du" if cree else "Mise à jour du", nom))

            permissions, introuvables = resoudre_permissions(specs)
            groupe.permissions.set(permissions)

            for spec in introuvables:
                self.stdout.write(self.style.WARNING(
                    '  ! Aucune permission ne correspond à "%s"' % spec))

            self.stdout.write("  %d permission(s) affectée(s)" % permissions.count())

        self.stdout.write(self.style.SUCCESS("Groupes initialisés"))

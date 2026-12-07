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
            "nom du groupe": ["libellé permission 1", "libellé * joker", "*"],
            ...
        },
        "parametres": {
            "code_parametre": "valeur",
            ...
        },
        "modeles": {
            "app_label.NomModele": {
                "filtre": {"pk": 1},
                "champs": {"champ_bool": true, "champ_texte": "valeur"},
                "creer": false,
                "champs_creation": {"champ_initial": "valeur"}
            },
            "app_label.AutreModele": [
                {"filtre": {...}, "champs": {...}, "creer": true},
                ...
            ]
        }
    }

La section "parametres" enregistre des paramètres clés/valeurs dans la table
portail_parametres (equivalent à l'écran Paramétrage > Configuration globale).
Ex: {"type_compte": "individu"} pour activer le "Compte Individu".

La section "modeles" met à jour des champs de n'importe quel modèle Django
(équivalent à cocher une case dans un écran de paramétrage). Le "filtre"
sélectionne le ou les objets à modifier (ex: {"pk": 1} pour l'organisateur),
"champs" contient les valeurs à écrire. Ex:
{"core.Organisateur": {"filtre": {"pk": 1}, "champs": {"ent_active": true}}}
pour activer "ENT activé" dans Paramétrage > Paramètres ENT.
Avec "creer": true, si aucun objet ne correspond au filtre, il est créé
avec les valeurs du filtre (ex: pk), des champs et des "champs_creation".
Les "champs_creation" ne sont écrits qu'à la création : ils ne sont jamais
ré-appliqués lors des exécutions suivantes (ex: nom="CHANGE_ME" temporaire).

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


def charger_config(chemin):
    """ Charge et valide le fichier JSON de configuration. """
    try:
        with open(chemin, encoding="utf-8") as fichier:
            config = json.load(fichier)
    except (OSError, ValueError) as exc:
        raise CommandError('Impossible de lire le fichier "%s" : %s' % (chemin, exc))

    if not isinstance(config, dict):
        raise CommandError('Le fichier "%s" doit contenir un objet JSON' % chemin)
    return config


class Command(BaseCommand):
    help = "Initialise les groupes, permissions et paramètres depuis le fichier JSON"

    def add_arguments(self, parser):
        parser.add_argument(
            "--fichier", "-f", default=FICHIER_DEFAUT,
            help="Chemin du fichier JSON de configuration (défaut : %(default)s)")

    def handle(self, *args, **kwargs):
        chemin = kwargs["fichier"]
        config = charger_config(chemin)
        self.stdout.write('Configuration chargée depuis "%s"' % chemin)

        for nom, specs in config.get("groupes", {}).items():
            groupe, cree = Group.objects.get_or_create(name=nom)
            self.stdout.write('%s groupe "%s"' % ("Création du" if cree else "Mise à jour du", nom))

            permissions, introuvables = resoudre_permissions(specs)
            groupe.permissions.set(permissions)

            for spec in introuvables:
                self.stdout.write(self.style.WARNING(
                    '  ! Aucune permission ne correspond à "%s"' % spec))

            self.stdout.write("  %d permission(s) affectée(s)" % permissions.count())

        parametres = config.get("parametres", {})
        if parametres:
            from django.core.cache import cache
            from core.models import PortailParametre

            for code, valeur in parametres.items():
                PortailParametre.objects.update_or_create(
                    code=code, defaults={"valeur": str(valeur)})
                self.stdout.write('Paramètre "%s" = "%s"' % (code, valeur))

            # Invalide les caches comme le fait l'écran de configuration
            cache.delete("parametres_portail")
            cache.delete("configuration_globale")

        modeles = config.get("modeles", {})
        if modeles:
            from django.apps import apps
            from django.core.cache import cache

            for cible, spec in modeles.items():
                try:
                    modele = apps.get_model(cible)
                except (LookupError, ValueError):
                    raise CommandError('Modèle inconnu : "%s"' % cible)

                # Une spec unique (dict) ou plusieurs (liste)
                specs = spec if isinstance(spec, list) else [spec]

                for spec in specs:
                    filtre = spec.get("filtre", {})
                    champs = spec.get("champs", {})
                    objets = modele.objects.filter(**filtre)

                    if objets.exists():
                        nb = objets.update(**champs)
                        self.stdout.write(
                            '%s : %d objet(s) mis à jour (%s)' % (
                                cible, nb, ", ".join("%s=%s" % item for item in champs.items())))
                    elif spec.get("creer"):
                        valeurs = dict(filtre)
                        valeurs.update(champs)
                        valeurs.update(spec.get("champs_creation", {}))
                        objet = modele.objects.create(**valeurs)
                        self.stdout.write(
                            '%s : objet créé (pk=%s, %s)' % (
                                cible, objet.pk,
                                ", ".join("%s=%s" % item for item in champs.items())))
                    else:
                        self.stdout.write(self.style.WARNING(
                            '%s : aucun objet ne correspond au filtre %s' % (cible, filtre)))

            cache.delete("organisateur")

        self.stdout.write(self.style.SUCCESS("Initialisation terminée"))

#  Copyright (c) 2019-2021 Ivan LUCAS.
#  Noethysweb, application de gestion multi-activités.
#  Distribué sous licence GNU GPL.

from django.apps import AppConfig


class init_instance(AppConfig):
    """ Plugin d'initialisation des instances (groupes, permissions, données) """
    name = "plugins.init_instance"

    # Titre du plugin (requis par le mécanisme de menu, sans menu visible)
    titre = "Initialisation"
    icone = "cogs"

    # Aucun menu : ce plugin ne fournit que des commandes de gestion
    menu = []

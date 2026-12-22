# Digita Marketing

Site de l'agence Digita Marketing (https://digita.buzz) : vitrine, blog, formations en ligne,
espace élève, paiement, projets clients et administration.

Application Python (FastAPI + Jinja2) dans `python/`, base PostgreSQL. L'ancienne version PHP
(hébergement OVH) a été retirée après conversion ; elle reste dans l'historique git
(dernier commit PHP : `920b9dd`).

- `python/digita/` : application (routes, modèles, templates, services)
- `public/` : fichiers statiques servis tels quels
- `python/deploy/` : déploiement sur le VPS INES (conteneur `digita-web`, nginx, import de données)
- `database/` : exports et migrations MySQL d'origine (source de l'import PostgreSQL)
- `docs/migrations/SUIVI_CONVERSION_PYTHON.md` : historique de la conversion et procédure de mise en ligne

Tests : `cd python && pip install -r requirements-dev.txt && pytest -q`

## Rôle de chaque site de l'écosystème (validé par Anthony le 10/12/2026)

Un site par question que se pose le client :

| Site | Question du client | Contenu |
| --- | --- | --- |
| **DIGITA** (digita.buzz) | « Je veux un service en ligne » | sites, marketing, automatisation, services pro en marque blanche |
| **POLYServices** (polys-services.com) | « Je veux quelqu'un qui vient chez moi » | artisans et pros de terrain à La Réunion, conciergerie, construction |
| **MultiProShop** (multiproshop.com) | « Je veux un bien » | acheter (boutiques de niche) ; ensuite louer (location multi-loueurs : véhicules, matériel, lieux d'événements), puis petites annonces ; deals et enchères seulement si la demande suit |
| **Tony Alpha 8.0** (tonyalpha80.com) | « Par où commencer ? » | la marque, ALIAS et l'annuaire (Répertoire 8.0) qui oriente vers les autres |
| **INES** | (invisible pour le client) | le moteur : clés, IA, e-mails, paiements, suivi |

Chaque site renvoie vers les autres avec ces mêmes rôles (pied de page, page « écosystème »). Une offre
nouvelle va sur le site qui répond à la question du client, jamais sur deux sites à la fois.

# Clients, devis et factures (admin DIGITA ↔ INES)

22/12/2026, demande d'Anthony : gérer clients et prospects depuis l'admin DIGITA, faire et envoyer devis et
factures, échanger des documents avec les clients pros, le tout synchronisé avec INES, et pouvoir confier à
DIGITA des clients saisis dans INES. Les écrans et le code viennent de POLYServices (`docs/ESPACES.md` de
POLYServices), adaptés à un seul propriétaire (l'admin DIGITA) et sans espace pro (pas de sous-traitants).

## Ce que fait l'admin (menu « Clients », `/admin/clients`)

- Fiches clients et prospects : coordonnées, étiquettes, notes, projets du site liés (même e-mail), fil
  d'échanges (message au client par e-mail ou note privée), documents (photos sans GPS, PDF contrôlés).
- « Nouveau prospect + devis » : la fiche et le devis brouillon en un formulaire. « Créer une fiche prospect »
  depuis un message de contact.
- Devis et factures dans INES (compte d'Anthony, identité « DIGITA », TVA 0 % art. 293 B par défaut) : éditeur
  avec aperçu PDF, envoi par INES avec le PDF et un lien vers `/document/<jeton>` où le client signe, WhatsApp,
  facture totale, d'acompte ou de solde, règlement, révision. INES numérote : une seule série pour TONY ALPHA 8.0
  (DIGITA et POLYServices).
- Signatures d'e-mail et logos des identités : `/admin/signatures` (directement dans INES).
- Espace du client sans inscription : `/espace/<jeton>` (devis, factures, documents, messages, dépôt de fichiers).

## Synchro avec INES

- Chaque fiche est un contact INES, étiquettes « DIGITA » et « DIGITA client » ou « DIGITA prospect »
  (`services/contacts_sync.py`). Modifier d'un côté met à jour l'autre ; supprimer une fiche retire seulement
  les étiquettes DIGITA du contact.
- **Confier un client d'INES à DIGITA** : dans INES, ajouter l'étiquette « DIGITA » au contact. La fiche apparaît
  dans l'admin DIGITA avec ses devis et factures déjà faits dans INES. Pour les clients déjà étiquetés avant la
  mise en service : bouton « Synchroniser avec INES » dans `/admin/clients`.
- Les contacts sans étiquette « DIGITA » (POLYServices, CRM d'INES) ne sont jamais importés.

## Mise en service

1. INES : PR INES #249 déployée (webhooks vers plusieurs sites, filtre `client_id`).
2. Base : `python tools/apply_sql.py <url> ../database/migrations/2026_12_22_clients_devis_factures.sql`.
3. `.env` de DIGITA : `INES_WEBHOOK_SECRET=<secret>` (le même que dans INES pour l'adresse de DIGITA).
4. `.env.production` d'INES :
   - `PARTNER_WEBHOOKS` : pour le compte d'Anthony, une liste avec POLYServices et
     `{"url": "http://digita-web:8000/internal/ines/webhook", "secret": "<secret>"}` ;
   - `PROJECT_CRON_JOBS` : `"digita-outbox": {"url": "http://digita-web:8000/internal/cron/outbox", "cron": "*/5 * * * *"}`.
5. Déployer DIGITA (nouveau volume `digita-storage` pour les documents, créé par compose).
6. Dans INES, vérifier l'identité de facturation « DIGITA » (logo, mentions 293 B) : elle est proposée par
   défaut dans les devis.

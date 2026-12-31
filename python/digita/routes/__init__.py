"""Table des routes, dans le même ordre que public/index.php.

Chaque entrée : (méthode, chemin PHP avec :param, fonction).
"""
from .. import grille
from ..realisations import AGENT_URL
from . import pages, blog, formations, tools, auth, leads, chatbot, analytics, learning, payment, projects, admin, automation, shop, logos
from . import clients, portail

R = []


def get(path, fn):
    R.append(("GET", path, fn))


def post(path, fn):
    R.append(("POST", path, fn))


get("/", pages.home)
get("/apercu-accueil", pages.redirect_to("/"))  # ancien aperçu de l'accueil, publié le 07/11/2026
# Page de vente Agent IA 24/7 : dans le Page Builder INES depuis le 05/11/2026 (comme lp48), servie sur son sous-domaine.
get("/agent24-7", pages.moved_to(AGENT_URL))
get("/accueil-v2", pages.moved_to(AGENT_URL))
get("/sitemap.xml", automation.sitemap)
get("/newsletter/unsubscribe", automation.unsubscribe)
# Tâches planifiées, appelées par INES (voir routes/automation.py)
post("/internal/cron/newsletter", automation.newsletter)
post("/internal/cron/email-sequences", automation.email_sequences)
post("/internal/cron/reconcile-orders", automation.reconcile_orders)
post("/internal/cron/outbox", automation.outbox)
post("/internal/ines/webhook", automation.ines_webhook)

# ---------------------------------------------------------------- pages sans inscription des clients (22/12/2026)
get("/document/:token", portail.document)
get("/document/:token/pdf", portail.document_pdf)
post("/document/:token/decision", portail.document_decide)
get("/espace/:token", portail.space)
post("/espace/:token/message", portail.space_message)
post("/espace/:token/documents", portail.space_upload)
get("/espace/:token/document/:doc", portail.space_document)

# ---------------------------------------------------------------- blog
get("/blog", blog.index)
get("/blog/search", blog.search)
get("/blog/categorie/:slug", blog.category)
get("/blog/:slug", blog.show)

# ---------------------------------------------------------------- formations
get("/formations", formations.index)
get("/formations/search", formations.search)
get("/mes-formations", learning.my_formations)
get("/formations/categorie/:slug", formations.category)
post("/formations/:slug/inscription", learning.enroll)
get("/formations/:slug/learn", learning.learn)
post("/formations/complete-lesson", learning.complete_lesson)
get("/formations/quiz/:id", learning.quiz)
post("/formations/quiz/:id/submit", learning.submit_quiz)
get("/formations/quiz/:id/results", learning.quiz_results)
post("/formations/:id/review", learning.review)
get("/formations/:id/certificate", learning.certificate)
get("/certificat/verifier", formations.verify_certificate)
get("/formations/:slug/landing", formations.landing)
get("/formations/checkout/:id", payment.checkout)
post("/formations/checkout/:id", payment.process_checkout)
get("/paiement/succes", payment.success)
get("/paiement/annulation", payment.cancel)
post("/api/validate-promo", payment.validate_promo)
get("/mes-commandes", payment.my_orders)
get("/mes-commandes/:id", payment.order_detail)
get("/facture/:id", payment.invoice)

# ---------------------------------------------------------------- leads / projets
post("/api/audit-request", leads.submit_audit)
get("/api/booking/slots", leads.booking_slots)
get("/rendez-vous/annuler", leads.cancel_booking_form)
post("/rendez-vous/annuler", leads.cancel_booking)
post("/contact", leads.submit_contact)
post("/boutique/prevenir", leads.boutique_waitlist)
# Boutique : commande et paiement (Stripe via INES), téléchargements personnels (digita/boutique.py)
get("/boutique/commander/:slug", shop.checkout)
post("/boutique/commander/:slug", shop.process)
get("/telecharger/:token", shop.download)
post("/mes-commandes/:id/nouveaux-liens", shop.renew)
post("/newsletter/subscribe", leads.subscribe_newsletter)
get("/projets/brief", projects.brief_form)
post("/projets/brief", projects.submit_brief)
post("/api/project-quote", projects.ajax_quote)
get("/espace-client", projects.dashboard)
get("/espace-client/projet/:id", projects.show)
post("/espace-client/projet/:id/message", projects.send_message)
post("/webhook/webox", projects.webhook_webox)

# ---------------------------------------------------------------- chatbot
post("/api/chatbot/message", chatbot.send_message)
get("/api/chatbot/history", chatbot.history)
post("/api/chatbot/qualify", chatbot.qualify)
post("/api/chatbot/appointment", chatbot.appointment)
get("/api/chatbot/slots", chatbot.slots)

# ---------------------------------------------------------------- outils gratuits
get("/outils", tools.index)  # redéclarée plus bas (OutilsController), comme en PHP
get("/outils/audit-seo", tools.seo_audit)
post("/outils/audit-seo", tools.seo_audit_post)
get("/outils/meta-generator", tools.meta_generator)
post("/outils/meta-generator", tools.meta_generator_post)
get("/outils/roi-calculator", tools.roi_calculator)
post("/outils/roi-calculator", tools.roi_calculator_post)
post("/api/roi-calculate", tools.roi_ajax)
get("/outils/calendrier-editorial", tools.editorial_calendar)
post("/outils/calendrier-editorial", tools.editorial_calendar_post)

# ---------------------------------------------------------------- analytics
post("/api/analytics/pageview", analytics.pageview)
post("/api/analytics/conversion", analytics.conversion)

for _f in grille.FORMATIONS_INES:  # avant /formations/:slug (formations du catalogue DIGITA)
    get("/formations/" + _f["id"], formations.ines_formation(_f["id"]))
get("/formations/:slug", formations.show)
get("/boutique", pages.boutique)
get("/solutions", pages.solutions)
get("/solution", pages.redirect_to("/solutions"))
# Anciennes adresses du site PHP (boutique fictive, fiches solutions) encore connues de Google : 301.
get("/favicon.ico", logos.favicon)  # suit l'icône choisie dans /admin/logos
get("/manifest.json", logos.manifest)
get("/solutions/categorie/:cat", pages.moved_to("/solutions"))
get("/solutions/:slug", pages.moved_to("/solutions"))
get("/boutique/search", pages.boutique_search)
get("/boutique/categorie/formations", pages.moved_to("/formations"))
get("/boutique/categorie/outils", pages.moved_to("/outils"))
get("/boutique/categorie/services", pages.moved_to("/services"))
get("/boutique/categorie/:cat", pages.moved_to("/solutions"))
get("/boutique/pack-formation-marketing", pages.moved_to("/formations"))
get("/boutique/suite-outils-marketing", pages.moved_to("/outils"))
get("/boutique/:slug", shop.product_page)  # fiche produit, ou 301 vers /solutions pour les anciennes fiches PHP
get("/a-propos", pages.about)
get("/services", pages.services)
get("/catalogue", pages.moved_to("/services"))  # catalogue en dur supprimé le 08/11/2026 : /services fait foi
# Pages jamais livrées en PHP (templates absents) : renvoyées vers « À propos » en attendant.
get("/portfolio", pages.redirect_to("/a-propos"))
get("/equipe", pages.redirect_to("/a-propos"))
get("/contact", pages.contact)
get("/diagnostic", pages.diagnostic)
get("/support", pages.support)
get("/tarifs", pages.tarifs)
get("/api/catalogue", pages.ines_catalogue)
get("/outils", pages.outils)
get("/formation", pages.redirect_to("/formations"))

# ---------------------------------------------------------------- pages légales
get("/mentions-legales", pages.legal("mentions-legales", "Mentions Légales | DIGITA"))
get("/politique-confidentialite", pages.legal("politique-confidentialite", "Politique de Confidentialité | DIGITA"))
get("/conditions-generales", pages.legal("conditions-generales", "Conditions Générales | DIGITA"))
get("/cookies", pages.legal("cookies", "Politique des Cookies | DIGITA"))

# ---------------------------------------------------------------- authentification
get("/connexion", auth.show_login)
post("/connexion", auth.login)
get("/inscription", auth.show_register)
get("/mon-compte/mot-de-passe", auth.show_change_password)
post("/mon-compte/mot-de-passe", auth.change_password)
post("/inscription", auth.register)
get("/auth/ines", auth.ines_start)
get("/auth/ines/callback", auth.ines_callback)
get("/mot-de-passe-oublie", auth.show_forgot)
post("/mot-de-passe-oublie", auth.forgot)
get("/reinitialiser-mot-de-passe", auth.show_reset)
post("/reinitialiser-mot-de-passe", auth.reset)

# ---------------------------------------------------------------- administration
get("/admin/dashboard", admin.dashboard)
# Clients et prospects, devis et factures par INES (22/12/2026, repris de POLYServices)
get("/admin/clients", clients.clients_list)
post("/admin/clients/synchroniser", clients.sync_ines)
get("/admin/clients/nouveau", clients.fiche_new)
post("/admin/clients/nouveau", clients.fiche_create)
get("/admin/clients/ines/:id", clients.from_ines)
get("/admin/clients/:id", clients.fiche_show)
post("/admin/clients/:id", clients.fiche_save)
post("/admin/clients/:id/message", clients.fiche_message)
post("/admin/clients/:id/documents", clients.fiche_upload)
get("/admin/clients/:id/document/:doc", clients.fiche_document)
post("/admin/clients/:id/document/:doc/supprimer", clients.fiche_document_delete)
post("/admin/clients/:id/lien", clients.fiche_link)
post("/admin/clients/:id/devis", clients.fiche_devis)
get("/admin/clients/:id/devis/:doc", clients.fiche_devis_edit)
post("/admin/clients/:id/devis/:doc", clients.fiche_devis_save)
post("/admin/clients/:id/devis/:doc/apercu", clients.fiche_devis_preview)
post("/admin/clients/:id/facturation/:doc", clients.fiche_billing_update)
post("/admin/clients/:id/facturation/:doc/apercu", clients.fiche_billing_preview)
get("/admin/clients/:id/facturation/:doc", clients.fiche_billing_pdf)
get("/admin/signatures", clients.signatures_view)
post("/admin/signatures", clients.signature_create)
post("/admin/signatures/identites/:id/logo", clients.identity_logo)
post("/admin/signatures/:id", clients.signature_update)
get("/admin/contacts", admin.contacts)
get("/admin/contacts/read", admin.contact_read)
get("/admin/contacts/replied", admin.contact_replied)
get("/admin/contacts/:id", admin.contact_show)
get("/admin/newsletters", admin.newsletters)
# Pages factices supprimées le 08/11/2026 : les campagnes e-mail se font dans INES (Listmonk)
get("/admin/campaigns", pages.redirect_to("/admin/newsletters"))
get("/admin/webhooks", pages.redirect_to("/admin/dashboard"))
get("/admin/newsletters/apercu", admin.newsletter_preview)
get("/admin/boutique", admin.boutique)
get("/admin/rgpd", admin.privacy)
get("/admin/rgpd/export", admin.privacy_export)
post("/admin/rgpd/effacer", admin.privacy_erase)
get("/admin/boutique/fichier/:name", admin.boutique_file)
get("/admin/newsletters/export", admin.export_newsletters)
get("/admin/logout", admin.logout)
get("/admin/articles", admin.articles)
get("/admin/articles/new", admin.article_new)
post("/admin/articles/store", admin.article_store)
get("/admin/articles/edit/:id", admin.article_edit)
post("/admin/articles/update/:id", admin.article_update)
post("/admin/articles/delete/:id", admin.article_delete)
post("/admin/articles/upload-image", admin.article_upload_image)
get("/admin/formations", admin.formations)
get("/admin/formations/new", admin.formation_new)
post("/admin/formations/store", admin.formation_store)
get("/admin/formations/edit/:id", admin.formation_edit)
post("/admin/formations/update/:id", admin.formation_update)
post("/admin/formations/delete/:id", admin.formation_delete)
# Logos du site (lettrage, icône ronde ; clair et sombre), modifiables sans redéploiement
get("/admin/logos", logos.logos_view)
post("/admin/logos/:logo/:theme", logos.logo_upload)
post("/admin/logos/:logo/:theme/origine", logos.logo_reset)
get("/admin/media", admin.media)
post("/admin/media/upload", admin.media_upload)
post("/admin/media/delete", admin.media_delete)
get("/admin/analytics", admin.analytics)
get("/admin/projects", admin.projects)
get("/admin/projects/:id", admin.project_show)
post("/admin/projects/:id/status", admin.project_status)
post("/admin/projects/:id/message", admin.project_message)
post("/admin/projects/:id/note", admin.project_note)
post("/admin/projects/:id/generate", admin.project_generate)
post("/admin/projects/:id/task", admin.project_task)
post("/admin/projects/task/update", admin.project_task_update)
post("/admin/projects/:id/price", admin.project_price)

ROUTES = R

from django.urls import path
from appli.views import *
from appli.auth_views import login_view, logout_view
from appli.whatsapp_views import wa_catalogue, wa_commande, wa_facture

urlpatterns = [

    # ─── AUTH ───────────────────────────────────────────────────────
    path('login/',   login_view,  name='login'),
    path('logout/',  logout_view, name='logout'),

    # ─── DASHBOARD ──────────────────────────────────────────────────
    path('', index, name='index.html'),

    # ─── PRODUITS ───────────────────────────────────────────────────
    path('produits/',                    produit,          name='produit'),
    path('produit/<int:p_id>/',          detail,           name='detail.html'),
    path('produit/nouveau/',             form,             name='form'),
    path('produit/modifier/<int:p_id>/', update,           name='update'),
    path('produit/supprimer/<int:p_id>/',delete,           name='delete'),
    path('produit/qr/<int:p_id>/',       qr_code_produit,  name='qr_code_produit'),

    # ─── MOUVEMENTS ─────────────────────────────────────────────────
    path('mouvements/',     mouvement, name='mouv'),
    path('mouvements/new/', transact,  name='transact'),

    # ─── PANIER ─────────────────────────────────────────────────────
    path('panier/',                      voir_panier,         name='voir_panier'),
    path('panier/ajouter/<int:p_id>/',   ajouter_au_panier,   name='ajouter_au_panier'),
    path('panier/modifier/<int:p_id>/',  modifier_quantite,   name='modifier_quantite'),
    path('panier/supprimer/<int:p_id>/', supprimer_du_panier, name='supprimer_du_panier'),
    path('panier/vider/',                vider_panier,        name='vider_panier'),

    # ─── COMMANDES ──────────────────────────────────────────────────
    path('commandes/',                             liste_commandes,    name='liste_commandes'),
    path('commandes/valider/',                     valider_commande,   name='valider_commande'),
    path('commandes/<int:cmd_id>/',                detail_commande,    name='detail_commande'),
    path('commandes/<int:commande_id>/livrer/',    valider_livraison,  name='valider_livraison'),
    path('commandes/<int:commande_id>/annuler/',   annuler_commande,   name='annuler_commande'),
    path('commandes/<int:commande_id>/supprimer/', supprimer_commande, name='supprimer_commande'),

    # ─── EXPORTS PDF ────────────────────────────────────────────────
    path('commandes/<int:cmd_id>/pdf/', export_commande_pdf, name='export_commande_pdf'),
    path('stock/rapport-pdf/',          export_stock_pdf,    name='export_stock_pdf'),

    # ─── FOURNISSEURS ───────────────────────────────────────────────
    path('fournisseurs/',                     liste_fournisseurs,    name='liste_fournisseurs'),
    path('fournisseurs/nouveau/',             creer_fournisseur,     name='creer_fournisseur'),
    path('fournisseurs/<int:f_id>/modifier/', modifier_fournisseur,  name='modifier_fournisseur'),
    path('fournisseurs/<int:f_id>/supprimer/',supprimer_fournisseur, name='supprimer_fournisseur'),

    # ─── CATÉGORIES ─────────────────────────────────────────────────
    path('categories/',                      liste_categories,    name='liste_categories'),
    path('categories/nouvelle/',             creer_categorie,     name='creer_categorie'),
    path('categories/<int:c_id>/modifier/',  modifier_categorie,  name='modifier_categorie'),
    path('categories/<int:c_id>/supprimer/', supprimer_categorie, name='supprimer_categorie'),

    # ─── RECHERCHE & STATS ──────────────────────────────────────────
    path('recherche/',    recherche_globale, name='recherche'),
    path('statistiques/', statistiques,      name='statistiques'),

    # ─── WHATSAPP API ───────────────────────────────────────────────
    path('api/whatsapp/catalogue/', wa_catalogue, name='wa_catalogue'),
    path('api/whatsapp/commande/',  wa_commande,  name='wa_commande'),
    path('api/whatsapp/facture/',   wa_facture,   name='wa_facture'),

]
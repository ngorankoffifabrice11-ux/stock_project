from django.contrib import admin
from .models import Categorie, Fournisseur, Produit, Transaction, Commande, LigneCommande

# --- CONFIGURATION DES LIGNES DE COMMANDE (INLINE) ---
# Cela permet de voir les produits achetés directement à l'intérieur de la fiche Commande
class LigneCommandeInline(admin.TabularInline):
    model = LigneCommande
    extra = 0 # Empêche d'afficher des lignes vides inutiles
    readonly_fields = ('produit', 'quantite', 'prix_unitaire') # Empêche la modification accidentelle
    can_delete = False

# --- ADMIN COMMANDE (L'essentiel pour voir les infos clients) ---
class CommandeAdmin(admin.ModelAdmin):
    # Colonnes affichées dans la liste globale
    list_display = ('id', 'client_nom', 'telephone', 'total', 'date_commande', 'statut')
    
    # Filtres sur le côté
    list_filter = ('statut', 'date_commande')
    
    # Barre de recherche (pratique pour chercher un client par nom ou tel)
    search_fields = ('client_nom', 'telephone', 'adresse')
    
    # Intégration des produits achetés dans la vue de détail
    inlines = [LigneCommandeInline]
    
    # Organisation des champs dans la fiche détaillée
    fieldsets = (
        ('Informations Client', {
            'fields': ('client_nom', 'telephone', 'adresse')
        }),
        ('Détails Commande', {
            'fields': ('statut', 'total')
        }),
    )

# --- TES AUTRES CLASSES ADMIN (DÉJÀ EXISTANTES) ---

class CategorieAdmin(admin.ModelAdmin):
    list_display = ('nom', 'description')

class FournisseurAdmin(admin.ModelAdmin):
    list_display = ('nom', 'telephone', 'email')

class ProduitAdmin(admin.ModelAdmin):
    list_display = ('nom', 'reference', 'prix_vente', 'quantite_stock', 'categorie')
    list_filter = ('categorie',)
    search_fields = ('nom', 'reference')
    prepopulated_fields = {"slug": ("nom",)} # Génère le slug en direct pendant la saisie

class TransactionAdmin(admin.ModelAdmin):
    list_display = ('produit', 'type', 'quantite', 'date')
    list_filter = ('type', 'date')

# --- ENREGISTREMENT DE TOUS LES MODÈLES ---
admin.site.register(Categorie, CategorieAdmin)
admin.site.register(Fournisseur, FournisseurAdmin)
admin.site.register(Produit, ProduitAdmin)
admin.site.register(Transaction, TransactionAdmin)
admin.site.register(Commande, CommandeAdmin) # Nouveau
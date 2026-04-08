from django.db import models

# Create your models here.
from django.db import models, transaction
from django.utils import timezone
from django.utils.text import slugify
import uuid

# --- 1. CATÉGORIE ---
class Categorie(models.Model):
    nom = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    def __str__(self): return self.nom
    class Meta:
        verbose_name = "Catégorie"
        ordering = ['nom']

# --- 2. FOURNISSEUR ---
class Fournisseur(models.Model):
    nom = models.CharField(max_length=200)
    telephone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    adresse = models.TextField(blank=True)
    def __str__(self): return self.nom
    class Meta:
        verbose_name = "Fournisseur"

# --- 3. PRODUIT ---
class Produit(models.Model):
    nom = models.CharField(max_length=200)
    reference = models.CharField(max_length=50, unique=True)
    slug = models.SlugField(unique=True, blank=True, null=True)
    description = models.TextField(blank=True)
    prix_achat = models.DecimalField(max_digits=10, decimal_places=2)
    prix_vente = models.DecimalField(max_digits=10, decimal_places=2)
    quantite_stock = models.PositiveIntegerField(default=0)
    seuil_alerte = models.PositiveIntegerField(default=5)
    image_url = models.URLField(max_length=500, blank=True, null=True, verbose_name="Lien de l'image")

    categorie = models.ForeignKey(Categorie, on_delete=models.SET_NULL, null=True, related_name='produits')
    fournisseur = models.ForeignKey(Fournisseur, on_delete=models.SET_NULL, null=True, related_name='produits')

    def save(self, *args, **kwargs):
        # ✅ Génère un slug uniquement si absent
        if not self.slug:
            base_slug = slugify(self.nom)
            slug = base_slug
            # Si le slug existe déjà pour un autre produit, on ajoute un suffixe unique
            while Produit.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base_slug}-{uuid.uuid4().hex[:6]}"
            self.slug = slug
        super().save(*args, **kwargs)

    @property
    def en_rupture(self):
        return self.quantite_stock <= self.seuil_alerte

    def __str__(self):
        return f"{self.reference} — {self.nom}"

# --- 4. TRANSACTION ---
class Transaction(models.Model):
    ENTREE = 'entree'
    SORTIE = 'sortie'
    TYPE_CHOICES = [(ENTREE, 'Entrée'), (SORTIE, 'Sortie')]

    produit = models.ForeignKey(Produit, on_delete=models.PROTECT, related_name='transactions')
    type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    quantite = models.PositiveIntegerField()
    date = models.DateTimeField(default=timezone.now)
    motif = models.CharField(max_length=255, blank=True)

    def save(self, *args, **kwargs):
        if self.pk is None:  # Seulement à la création
            if self.type == self.ENTREE:
                self.produit.quantite_stock += self.quantite
            elif self.type == self.SORTIE:
                if self.produit.quantite_stock < self.quantite:
                    raise ValueError(f"Stock insuffisant pour {self.produit.nom}.")
                self.produit.quantite_stock -= self.quantite
            self.produit.save()
        super().save(*args, **kwargs)

    class Meta:
        ordering = ['-date']

# --- 5. COMMANDE ---
class Commande(models.Model):
    STATUTS = [
        ('en_attente', 'En attente'),
        ('paye', 'Payé'),
        ('livre', 'Livré'),
        ('annule', 'Annulé'),
    ]
    client_nom = models.CharField(max_length=200)
    telephone = models.CharField(max_length=20, blank=True)
    adresse = models.TextField(blank=True)
    date_commande = models.DateTimeField(auto_now_add=True)
    statut = models.CharField(max_length=20, choices=STATUTS, default='en_attente')
    total = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)

    def save(self, *args, **kwargs):
        if self.pk:
            ancienne_commande = Commande.objects.get(pk=self.pk)
            if ancienne_commande.statut != 'annule' and self.statut == 'annule':
                self.restaurer_stock()
        super().save(*args, **kwargs)

    def restaurer_stock(self):
        with transaction.atomic():
            for ligne in self.lignes.select_related('produit').all():
                if ligne.produit:
                    produit = Produit.objects.select_for_update().get(pk=ligne.produit.pk)
                    Transaction.objects.create(
                        produit=produit,
                        type='entree',
                        quantite=ligne.quantite,
                        motif=f"Réintégration : Annulation Commande #{self.id}"
                    )

    def __str__(self):
        return f"Commande #{self.id} — {self.client_nom}"

# --- 6. LIGNE DE COMMANDE ---
class LigneCommande(models.Model):
    commande = models.ForeignKey(Commande, related_name='lignes', on_delete=models.CASCADE)
    produit = models.ForeignKey(Produit, on_delete=models.SET_NULL, null=True)
    quantite = models.PositiveIntegerField(default=1)
    prix_unitaire = models.DecimalField(max_digits=10, decimal_places=2)

    @property
    def total_ligne(self):
        return self.quantite * self.prix_unitaire

    def __str__(self):
        nom_produit = self.produit.nom if self.produit else "Produit supprimé"
        return f"{self.quantite}x {nom_produit}"
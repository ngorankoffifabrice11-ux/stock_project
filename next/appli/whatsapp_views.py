"""
Endpoints Django appelés par le pont WhatsApp (Node.js).

Ajouter dans appli/urls.py :
    from appli.whatsapp_views import wa_catalogue, wa_commande, wa_facture
    urlpatterns += [
        path('api/whatsapp/catalogue/', wa_catalogue, name='wa_catalogue'),
        path('api/whatsapp/commande/',  wa_commande,  name='wa_commande'),
        path('api/whatsapp/facture/',   wa_facture,   name='wa_facture'),
    ]
"""

import json
import base64

from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from appli.models import Produit, Commande, LigneCommande, Transaction
from appli.utils.pdf_export import generate_commande_pdf
from django.db import transaction as db_transaction
from django.db.models import Q

WA_TOKEN = 'stockapp-secret-2026'


def check_token(request):
    return request.headers.get('X-WA-Token') == WA_TOKEN


# ─── 1. CATALOGUE AVEC IMAGES ────────────────────────────────────────────────

@csrf_exempt
def wa_catalogue(request):
    """
    Retourne la liste des produits avec leurs données complètes.
    Node.js télécharge les images depuis image_url et les envoie sur WhatsApp.
    """
    if not check_token(request):
        return JsonResponse({'error': 'Non autorisé'}, status=403)

    produits_qs = Produit.objects.select_related('categorie').filter(
        quantite_stock__gt=0
    ).order_by('categorie__nom', 'nom')[:20]

    if not produits_qs.exists():
        return JsonResponse({
            'produits': [],
            'message': '❌ Aucun produit disponible en ce moment.'
        })

    # Retourner les données complètes — Node.js gère l'envoi des images
    produits_data = []
    for p in produits_qs:
        produits_data.append({
            'id':             p.id,
            'nom':            p.nom,
            'reference':      p.reference,
            'description':    p.description or '',
            'prix_vente':     float(p.prix_vente),
            'quantite_stock': p.quantite_stock,
            'seuil_alerte':   p.seuil_alerte,
            'categorie':      p.categorie.nom if p.categorie else None,
            'image_url':      p.image_url or None,   # Node.js télécharge cette URL
        })

    return JsonResponse({'produits': produits_data})


# ─── 2. CRÉER UNE COMMANDE ───────────────────────────────────────────────────

@csrf_exempt
@require_http_methods(['POST'])
def wa_commande(request):
    """
    Crée une commande depuis un message WhatsApp.
    Format : "commande iPhone 15 2"
    """
    if not check_token(request):
        return JsonResponse({'error': 'Non autorisé'}, status=403)

    try:
        data       = json.loads(request.body)
        telephone  = data.get('telephone', '').strip()
        texte_brut = data.get('texte_brut', '').strip()
    except (json.JSONDecodeError, AttributeError):
        return JsonResponse({'success': False, 'message': 'Données invalides'}, status=400)

    # Parser : "commande iPhone 15 2" → produit="iPhone 15", quantite=2
    mots = texte_brut.split()
    if len(mots) < 3:
        return JsonResponse({
            'success': False,
            'message': '❌ Format incorrect.\nEnvoyez : *commande [produit] [quantité]*\nEx : commande iPhone 2'
        })

    try:
        quantite    = int(mots[-1])
        nom_produit = ' '.join(mots[1:-1])
    except ValueError:
        return JsonResponse({
            'success': False,
            'message': '❌ La quantité doit être un nombre.\nEx : commande iPhone 2'
        })

    if quantite <= 0:
        return JsonResponse({'success': False, 'message': '❌ Quantité invalide (minimum 1).'})

    # Chercher le produit
    produits = Produit.objects.filter(
        Q(nom__icontains=nom_produit) | Q(reference__icontains=nom_produit)
    ).filter(quantite_stock__gte=quantite)

    if not produits.exists():
        rupture = Produit.objects.filter(
            Q(nom__icontains=nom_produit) | Q(reference__icontains=nom_produit)
        ).first()
        if rupture:
            return JsonResponse({
                'success': False,
                'message': (
                    f'❌ *{rupture.nom}* est en rupture de stock.\n'
                    f'Stock disponible : {rupture.quantite_stock} unité(s).'
                )
            })
        return JsonResponse({
            'success': False,
            'message': (
                f'❌ Produit *{nom_produit}* introuvable.\n'
                f'Envoyez *catalogue* pour voir les produits disponibles.'
            )
        })

    produit = produits.first()
    total   = produit.prix_vente * quantite

    try:
        with db_transaction.atomic():
            cmd = Commande.objects.create(
                client_nom=f'Client WA {telephone}',
                telephone=telephone,
                adresse='Via WhatsApp',
                statut='en_attente',
                total=total,
            )
            LigneCommande.objects.create(
                commande=cmd,
                produit=produit,
                quantite=quantite,
                prix_unitaire=produit.prix_vente,
            )
            Transaction.objects.create(
                produit=produit,
                type='sortie',
                quantite=quantite,
                motif=f'Commande WhatsApp #{cmd.id} — {telephone}',
            )

        return JsonResponse({
            'success':     True,
            'commande_id': cmd.id,
            'produit':     produit.nom,
            'quantite':    quantite,
            'total':       float(total),
        })

    except Exception as e:
        return JsonResponse(
            {'success': False, 'message': f'❌ Erreur serveur : {str(e)}'},
            status=500
        )


# ─── 3. FACTURE PDF ──────────────────────────────────────────────────────────

@csrf_exempt
def wa_facture(request):
    """
    Retourne la dernière facture PDF du client.
    Node.js l'envoie en pièce jointe WhatsApp.
    """
    if not check_token(request):
        return JsonResponse({'error': 'Non autorisé'}, status=403)

    telephone = request.GET.get('telephone', '').strip()
    if not telephone:
        return JsonResponse({'message': '❌ Numéro de téléphone manquant.'})

    commande = Commande.objects.filter(
        telephone=telephone
    ).order_by('-date_commande').first()

    if not commande:
        return JsonResponse({
            'message': f'❌ Aucune commande trouvée pour ce numéro.'
        })

    lignes = commande.lignes.all()

    try:
        pdf_bytes = generate_commande_pdf(commande, lignes)
        response  = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="Facture_{commande.id}.pdf"'
        return response
    except Exception as e:
        return JsonResponse(
            {'message': f'❌ Erreur génération PDF : {str(e)}'},
            status=500
        )


# ─── 4. UTILITAIRES : Envoyer depuis Django ──────────────────────────────────

import requests as http_requests


def envoyer_whatsapp(telephone: str, message: str) -> bool:
    """Envoie un message WhatsApp depuis Django via le pont Node.js."""
    try:
        res = http_requests.post(
            'http://localhost:3000/send',
            json={'telephone': telephone, 'message': message},
            headers={'X-WA-Token': WA_TOKEN},
            timeout=5,
        )
        return res.status_code == 200
    except Exception:
        return False


def envoyer_pdf_whatsapp(
    telephone: str,
    pdf_bytes: bytes,
    filename: str = 'facture.pdf',
    caption: str = ''
) -> bool:
    """Envoie un PDF en pièce jointe WhatsApp depuis Django."""
    try:
        b64 = base64.b64encode(pdf_bytes).decode('utf-8')
        res = http_requests.post(
            'http://localhost:3000/send-pdf',
            json={
                'telephone':  telephone,
                'pdf_base64': b64,
                'filename':   filename,
                'caption':    caption,
            },
            headers={'X-WA-Token': WA_TOKEN},
            timeout=10,
        )
        return res.status_code == 200
    except Exception:
        return False
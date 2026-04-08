"""
Intégration Facebook Messenger — StockProdCI
=============================================
Permet de recevoir des commandes, afficher le catalogue
et envoyer des notifications via Messenger.

Configuration dans settings.py :
    MESSENGER_PAGE_TOKEN   = 'EAAxxxxx...'   # Page Access Token
    MESSENGER_VERIFY_TOKEN = 'mon_token_secret'  # Token de vérification webhook
    MESSENGER_APP_SECRET   = 'xxxxx'         # App Secret (optionnel, sécurité)

Ajouter dans appli/urls.py :
    from appli.messenger_views import messenger_webhook, messenger_catalogue_feed
    urlpatterns += [
        path('api/messenger/webhook/',       messenger_webhook,       name='messenger_webhook'),
        path('api/messenger/catalogue.json', messenger_catalogue_feed, name='messenger_catalogue_feed'),
    ]

Ajouter dans .env :
    MESSENGER_PAGE_TOKEN=EAAxxxxx
    MESSENGER_VERIFY_TOKEN=mon_token_secret
"""

import json
import hashlib
import hmac
import requests as http_requests

from django.conf import settings
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt

from appli.models import Produit, Commande, LigneCommande, Transaction
from appli.utils.pdf_export import generate_commande_pdf
from django.db import transaction as db_transaction
from django.db.models import Q

try:
    from appli.cinetpay_views import generer_lien_cinetpay
    CINETPAY_ACTIF = True
except ImportError:
    CINETPAY_ACTIF = False

# Groq pour l'IA
try:
    from groq import Groq
    groq_client = Groq(api_key=settings.GROQ_API_KEY)
    GROQ_ACTIF = True
except Exception:
    GROQ_ACTIF = False

GRAPH_API_URL = 'https://graph.facebook.com/v18.0/me/messages'


# ─── 1. WEBHOOK MESSENGER ────────────────────────────────────────────────────

@csrf_exempt
def messenger_webhook(request):
    """
    Point d'entrée unique du webhook Messenger.
    GET  → vérification initiale par Meta
    POST → réception des messages
    """
    if request.method == 'GET':
        return _verifier_webhook(request)

    if request.method == 'POST':
        return _traiter_message(request)

    return HttpResponse(status=405)


def _verifier_webhook(request):
    """
    Meta appelle cette URL pour vérifier le webhook lors de la configuration.
    Doit retourner hub.challenge si le token est valide.
    """
    mode      = request.GET.get('hub.mode', '')
    token     = request.GET.get('hub.verify_token', '')
    challenge = request.GET.get('hub.challenge', '')

    verify_token = getattr(settings, 'MESSENGER_VERIFY_TOKEN', '')

    if mode == 'subscribe' and token == verify_token:
        print('✅ Webhook Messenger vérifié')
        return HttpResponse(challenge, status=200)

    return HttpResponse('Token invalide', status=403)


@csrf_exempt
def _traiter_message(request):
    """Traite les messages entrants depuis Messenger."""
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'JSON invalide'}, status=400)

    if body.get('object') != 'page':
        return JsonResponse({'status': 'ignored'}, status=200)

    for entry in body.get('entry', []):
        for event in entry.get('messaging', []):
            sender_id = event.get('sender', {}).get('id', '')

            if not sender_id:
                continue

            # Message texte
            if 'message' in event and 'text' in event['message']:
                texte = event['message']['text'].strip()
                print(f"📩 Messenger [{sender_id}] : {texte}")
                _router_message(sender_id, texte)

            # Postback (bouton cliqué)
            elif 'postback' in event:
                payload = event['postback'].get('payload', '')
                print(f"🔘 Postback [{sender_id}] : {payload}")
                _traiter_postback(sender_id, payload)

    return JsonResponse({'status': 'ok'}, status=200)


# ─── 2. ROUTAGE DES MESSAGES ─────────────────────────────────────────────────

def _router_message(sender_id: str, texte: str):
    """Analyse le message et appelle la bonne fonction."""
    texte_lower = texte.lower()

    # Mots-clés prioritaires
    if texte_lower in ('catalogue', 'stock', 'produits'):
        return _envoyer_catalogue(sender_id)

    if texte_lower in ('facture', 'mes commandes', 'recu', 'reçu'):
        return _envoyer_facture(sender_id)

    if texte_lower in ('bonjour', 'salut', 'hello', 'bonsoir', 'aide', 'menu'):
        return _envoyer_menu(sender_id)

    # Analyse IA si Groq disponible
    if GROQ_ACTIF:
        analyse = _analyser_ia(texte)
        if analyse.get('intent') == 'commande' and analyse.get('produit'):
            return _creer_commande(
                sender_id,
                analyse['produit'],
                analyse.get('quantite', 1)
            )
        if analyse.get('intent') == 'chat' and analyse.get('reponse_directe'):
            return envoyer_message(sender_id, analyse['reponse_directe'])

    # Fallback
    _envoyer_menu(sender_id)


def _traiter_postback(sender_id: str, payload: str):
    """Gère les clics sur les boutons de menu."""
    if payload == 'CATALOGUE':
        _envoyer_catalogue(sender_id)
    elif payload == 'MENU':
        _envoyer_menu(sender_id)
    elif payload == 'FACTURE':
        _envoyer_facture(sender_id)
    elif payload.startswith('COMMANDER_'):
        # Ex: COMMANDER_15_2 → produit_id=15, quantite=2
        parts = payload.split('_')
        if len(parts) >= 3:
            try:
                produit_id = int(parts[1])
                quantite   = int(parts[2])
                produit    = Produit.objects.get(id=produit_id)
                _creer_commande_directe(sender_id, produit, quantite)
            except (ValueError, Produit.DoesNotExist):
                envoyer_message(sender_id, "❌ Produit introuvable.")


# ─── 3. ANALYSE IA GROQ ──────────────────────────────────────────────────────

def _analyser_ia(texte: str) -> dict:
    """Analyse l'intention du message avec Groq."""
    try:
        completion = groq_client.chat.completions.create(
            model='llama-3.1-8b-instant',
            response_format={'type': 'json_object'},
            messages=[
                {
                    'role': 'system',
                    'content': (
                        'Tu es l\'assistant de StockProdCI à Abidjan. '
                        'Analyse le message et retourne UNIQUEMENT ce JSON :\n'
                        '{"intent": "commande"|"chat"|"inconnu", '
                        '"produit": "nom ou null", '
                        '"quantite": nombre ou 1, '
                        '"reponse_directe": "réponse ou null"}'
                    )
                },
                {'role': 'user', 'content': texte}
            ]
        )
        return json.loads(completion.choices[0].message.content)
    except Exception as e:
        print(f"Erreur IA Groq : {e}")
        return {'intent': 'inconnu'}


# ─── 4. CATALOGUE ────────────────────────────────────────────────────────────

def _envoyer_catalogue(sender_id: str):
    """Envoie le catalogue produit avec images via Messenger."""
    produits = Produit.objects.filter(
        quantite_stock__gt=0
    ).select_related('categorie').order_by('categorie__nom', 'nom')[:10]

    if not produits.exists():
        return envoyer_message(sender_id, "❌ Aucun produit disponible en ce moment.")

    # Message d'intro
    envoyer_message(sender_id, f"📦 *Catalogue StockProdCI* — {produits.count()} produit(s) disponible(s)")

    # Envoyer chaque produit avec bouton Commander
    for p in produits:
        elements = [{
            'title':    p.nom,
            'subtitle': (
                f"Prix : {p.prix_vente:,.0f} XOF\n"
                f"Stock : {p.quantite_stock} unités\n"
                f"{p.categorie.nom if p.categorie else ''}"
            ),
            'buttons': [
                {
                    'type':    'postback',
                    'title':   '🛒 Commander 1',
                    'payload': f'COMMANDER_{p.id}_1',
                },
                {
                    'type':  'web_url',
                    'title': '🔍 Voir détails',
                    'url':   f'https://ton-domaine.com/produit/{p.id}/',
                }
            ]
        }]

        # Ajouter l'image si disponible
        if p.image_url:
            elements[0]['image_url'] = p.image_url

        _envoyer_template_generique(sender_id, elements)

    # Message de fin
    envoyer_message(
        sender_id,
        "Pour commander, dites simplement :\n"
        "\"Je veux 2 sacs de riz\" 🛒"
    )


def _envoyer_template_generique(sender_id: str, elements: list):
    """Envoie un message avec template générique (image + boutons)."""
    token = getattr(settings, 'MESSENGER_PAGE_TOKEN', '')
    if not token:
        return

    payload = {
        'recipient': {'id': sender_id},
        'message': {
            'attachment': {
                'type': 'template',
                'payload': {
                    'template_type': 'generic',
                    'elements': elements
                }
            }
        }
    }

    try:
        http_requests.post(
            GRAPH_API_URL,
            params={'access_token': token},
            json=payload,
            timeout=10,
        )
    except Exception as e:
        print(f"Erreur envoi template Messenger : {e}")


# ─── 5. CRÉER UNE COMMANDE ───────────────────────────────────────────────────

def _creer_commande(sender_id: str, nom_produit: str, quantite: int):
    """Crée une commande depuis un message IA Messenger."""
    produits = Produit.objects.filter(
        Q(nom__icontains=nom_produit) | Q(reference__icontains=nom_produit)
    ).filter(quantite_stock__gte=quantite)

    if not produits.exists():
        rupture = Produit.objects.filter(
            Q(nom__icontains=nom_produit) | Q(reference__icontains=nom_produit)
        ).first()
        if rupture:
            return envoyer_message(
                sender_id,
                f"❌ {rupture.nom} est en rupture de stock ({rupture.quantite_stock} restants)."
            )
        return envoyer_message(
            sender_id,
            f"❌ Produit « {nom_produit} » introuvable.\n"
            f"Tapez *catalogue* pour voir nos produits."
        )

    produit = produits.first()
    _creer_commande_directe(sender_id, produit, quantite)


def _creer_commande_directe(sender_id: str, produit, quantite: int):
    """Crée la commande en base et envoie le lien de paiement."""
    total = produit.prix_vente * quantite

    try:
        with db_transaction.atomic():
            cmd = Commande.objects.create(
                client_nom=f'Client Messenger {sender_id[:8]}',
                telephone='',
                adresse='Via Facebook Messenger',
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
                motif=f'Commande Messenger #{cmd.id} — {sender_id[:8]}',
            )

        # Générer le lien CinetPay
        lien_paiement = None
        if CINETPAY_ACTIF:
            lien_paiement = generer_lien_cinetpay(cmd)

        if lien_paiement:
            # Envoyer avec bouton de paiement
            _envoyer_template_bouton(
                sender_id,
                f"✅ Commande #{cmd.id} enregistrée !\n\n"
                f"📦 {produit.nom} × {quantite}\n"
                f"💰 Total : {total:,.0f} XOF\n\n"
                f"Cliquez pour payer :",
                [{'type': 'web_url', 'title': '💳 Payer maintenant', 'url': lien_paiement}]
            )
        else:
            envoyer_message(
                sender_id,
                f"✅ Commande #{cmd.id} enregistrée !\n\n"
                f"📦 {produit.nom} × {quantite}\n"
                f"💰 Total : {total:,.0f} XOF\n\n"
                f"Nous vous contacterons pour le paiement."
            )

    except Exception as e:
        envoyer_message(sender_id, f"❌ Erreur : {str(e)}")
        print(f"Erreur création commande Messenger : {e}")


def _envoyer_template_bouton(sender_id: str, texte: str, boutons: list):
    """Envoie un message avec boutons."""
    token = getattr(settings, 'MESSENGER_PAGE_TOKEN', '')
    if not token:
        return

    payload = {
        'recipient': {'id': sender_id},
        'message': {
            'attachment': {
                'type': 'template',
                'payload': {
                    'template_type': 'button',
                    'text':          texte[:640],
                    'buttons':       boutons[:3],
                }
            }
        }
    }

    try:
        http_requests.post(
            GRAPH_API_URL,
            params={'access_token': token},
            json=payload,
            timeout=10,
        )
    except Exception as e:
        print(f"Erreur envoi bouton Messenger : {e}")


# ─── 6. FACTURE ──────────────────────────────────────────────────────────────

def _envoyer_facture(sender_id: str):
    """
    Messenger ne supporte pas l'envoi de PDF directement.
    On envoie un lien de téléchargement vers Django.
    """
    commande = Commande.objects.filter(
        client_nom__icontains=sender_id[:8]
    ).order_by('-date_commande').first()

    if not commande:
        return envoyer_message(
            sender_id,
            "❌ Aucune commande trouvée.\n"
            "Passez d'abord une commande avec *catalogue* 📦"
        )

    lien_facture = f"https://ton-domaine.com/commandes/{commande.id}/pdf/"

    _envoyer_template_bouton(
        sender_id,
        f"📄 Votre dernière facture :\n"
        f"Commande #{commande.id} — {commande.total:,.0f} XOF",
        [{'type': 'web_url', 'title': '⬇️ Télécharger la facture', 'url': lien_facture}]
    )


# ─── 7. MENU D'ACCUEIL ───────────────────────────────────────────────────────

def _envoyer_menu(sender_id: str):
    """Envoie le menu principal avec boutons de navigation."""
    _envoyer_template_bouton(
        sender_id,
        "👋 Bienvenue chez StockProdCI ! 🇨🇮\n\n"
        "Que souhaitez-vous faire ?",
        [
            {'type': 'postback', 'title': '📦 Voir le catalogue', 'payload': 'CATALOGUE'},
            {'type': 'postback', 'title': '📄 Ma facture',        'payload': 'FACTURE'},
            {'type': 'web_url',  'title': '🌐 Notre boutique',
             'url': 'https://ton-domaine.com/produits/'},
        ]
    )


# ─── 8. ENVOYER UN MESSAGE SIMPLE ────────────────────────────────────────────

def envoyer_message(sender_id: str, texte: str) -> bool:
    """
    Envoie un message texte simple via Messenger.
    Utilisable depuis n'importe où dans Django.
    """
    token = getattr(settings, 'MESSENGER_PAGE_TOKEN', '')
    if not token:
        print("⚠ MESSENGER_PAGE_TOKEN non configuré")
        return False

    payload = {
        'recipient': {'id': sender_id},
        'message':   {'text': texte[:2000]},
    }

    try:
        res = http_requests.post(
            GRAPH_API_URL,
            params={'access_token': token},
            json=payload,
            timeout=10,
        )
        return res.status_code == 200
    except Exception as e:
        print(f"Erreur envoi Messenger : {e}")
        return False


def notifier_paiement_messenger(sender_id: str, commande) -> bool:
    """
    Notifie le client Messenger après confirmation du paiement CinetPay.
    À appeler depuis cinetpay_views._traiter_paiement_confirme()
    """
    if not sender_id:
        return False

    _envoyer_template_bouton(
        sender_id,
        f"✅ Paiement confirmé !\n\n"
        f"📦 Commande #{commande.id}\n"
        f"💰 {commande.total:,.0f} XOF\n\n"
        f"Votre commande est en préparation. Merci ! 🙏",
        [
            {'type': 'web_url', 'title': '📄 Télécharger la facture',
             'url': f'https://ton-domaine.com/commandes/{commande.id}/pdf/'}
        ]
    )
    return True


# ─── 9. FLUX CATALOGUE JSON (pour Facebook Commerce Manager) ─────────────────

def messenger_catalogue_feed(request):
    """
    Endpoint JSON pour le catalogue Facebook Commerce Manager.
    Facebook lit cette URL pour mettre à jour les produits de ta boutique.

    Configurer dans Commerce Manager → Catalogue → Sources de données → URL du flux
    URL : https://ton-domaine.com/api/messenger/catalogue.json
    """
    produits = Produit.objects.select_related('categorie').all()

    items = []
    for p in produits:
        item = {
            'id':            str(p.id),
            'title':         p.nom,
            'description':   p.description or p.nom,
            'availability':  'in stock' if p.quantite_stock > 0 else 'out of stock',
            'condition':     'new',
            'price':         f"{p.prix_vente} XOF",
            'link':          f"https://ton-domaine.com/produit/{p.id}/",
            'image_link':    p.image_url or '',
            'brand':         'StockProdCI',
        }
        if p.categorie:
            item['google_product_category'] = p.categorie.nom

        items.append(item)

    return JsonResponse({'data': items})
"""
Intégration Wave CI — StockProdCI
===================================
Configuration dans settings.py :
    WAVE_API_KEY        = 'wave_sn_prod_...'
    WAVE_WEBHOOK_SECRET = 'whsec_...'

Ajouter dans appli/urls.py :
    from appli.wave_views import wave_checkout, wave_webhook, wave_succes, wave_echec
    urlpatterns += [
        path('paiement/<int:cmd_id>/',         wave_checkout, name='wave_checkout'),
        path('paiement/succes/<int:cmd_id>/',  wave_succes,   name='wave_succes'),
        path('paiement/echec/<int:cmd_id>/',   wave_echec,    name='wave_echec'),
        path('api/paiement/wave-webhook/',     wave_webhook,  name='wave_webhook'),
    ]
"""

import json
import hmac
import hashlib
import requests as http_requests

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.contrib import messages
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth.decorators import login_required

from appli.models import Commande
from appli.utils.pdf_export import generate_commande_pdf

try:
    from appli.whatsapp_views import envoyer_whatsapp, envoyer_pdf_whatsapp
    WHATSAPP_ACTIF = True
except ImportError:
    WHATSAPP_ACTIF = False

WAVE_API_URL = 'https://api.wave.com/v1/checkout/sessions'


# ─── 1. CRÉER LA SESSION DE PAIEMENT WAVE ────────────────────────────────────

@login_required
def wave_checkout(request, cmd_id):
    """
    Génère un lien de paiement Wave et redirige le client dessus.
    """
    commande = get_object_or_404(Commande, id=cmd_id)

    # Vérifications préalables
    if commande.statut == 'paye':
        messages.warning(request, f"La commande #{cmd_id} est déjà payée.")
        return redirect('detail_commande', cmd_id=cmd_id)

    if commande.statut == 'annule':
        messages.error(request, "Impossible de payer une commande annulée.")
        return redirect('detail_commande', cmd_id=cmd_id)

    api_key = getattr(settings, 'WAVE_API_KEY', '')
    if not api_key:
        messages.error(request, "Clé API Wave non configurée dans settings.py.")
        return redirect('detail_commande', cmd_id=cmd_id)

    host       = request.build_absolute_uri('/').rstrip('/')
    url_succes = f"{host}/paiement/succes/{commande.id}/"
    url_echec  = f"{host}/paiement/echec/{commande.id}/"
    url_webhook = f"{host}/api/paiement/wave-webhook/"

    payload = {
        "amount":                int(commande.total),
        "currency":              "XOF",
        "error_url":             url_echec,
        "success_url":           url_succes,
        "backend_callback_url":  url_webhook,
        "client_reference_id":   f"STK-{commande.id}",
        "restrict_mobile":       False,
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type":  "application/json",
    }

    try:
        res = http_requests.post(
            WAVE_API_URL,
            json=payload,
            headers=headers,
            timeout=15,
        )
        res.raise_for_status()
        data = res.json()

        checkout_url = data.get('wave_launch_url') or data.get('checkout_url')
        if checkout_url:
            return redirect(checkout_url)

        messages.error(request, "Wave n'a pas retourné d'URL de paiement.")

    except http_requests.exceptions.Timeout:
        messages.error(request, "Wave ne répond pas. Réessayez dans quelques instants.")
    except http_requests.exceptions.HTTPError as e:
        messages.error(request, f"Erreur Wave : {e.response.text}")
    except Exception as e:
        messages.error(request, f"Erreur inattendue : {str(e)}")

    return redirect('detail_commande', cmd_id=cmd_id)


# ─── 2. WEBHOOK WAVE (confirmation automatique) ───────────────────────────────

@csrf_exempt
def wave_webhook(request):
    """
    Wave appelle cette URL automatiquement après chaque paiement.
    ⚠️ Doit être accessible depuis internet — utilise ngrok pour les tests.
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Méthode non autorisée'}, status=405)

    body = request.body

    # ── Vérification signature HMAC ──────────────────────────────────────────
    webhook_secret = getattr(settings, 'WAVE_WEBHOOK_SECRET', '')
    if webhook_secret:
        signature_recue = request.headers.get('Wave-Signature', '')

        # Correction : hmac.new → hmac.new (ton code avait cette erreur)
        signature_calculee = hmac.new(
            webhook_secret.encode('utf-8'),
            body,
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(signature_recue, f"sha256={signature_calculee}"):
            return JsonResponse({'error': 'Signature invalide'}, status=403)

    # ── Traitement de l'événement ────────────────────────────────────────────
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'JSON invalide'}, status=400)

    event_type = data.get('type', '')

    if event_type == 'checkout.session.completed':
        return _traiter_paiement_confirme(data)

    if event_type == 'checkout.session.failed':
        ref = data.get('data', {}).get('client_reference_id', '?')
        print(f"❌ Paiement Wave échoué — Ref : {ref}")
        return JsonResponse({'status': 'noted'}, status=200)

    # Autres événements ignorés silencieusement
    return JsonResponse({'status': 'ignored', 'type': event_type}, status=200)


def _traiter_paiement_confirme(data):
    """Marque la commande comme payée + notifie le client par WhatsApp."""
    try:
        session = data.get('data', {})
        ref     = session.get('client_reference_id', '')  # "STK-45"

        if not ref or '-' not in ref:
            return JsonResponse({'error': f'Référence invalide : {ref}'}, status=400)

        # Extraire l'ID : "STK-45" → 45
        try:
            cmd_id = int(ref.split('-')[1])
        except (IndexError, ValueError):
            return JsonResponse({'error': f'ID invalide : {ref}'}, status=400)

        # Récupérer la commande
        try:
            commande = Commande.objects.get(id=cmd_id)
        except Commande.DoesNotExist:
            return JsonResponse({'error': f'Commande {cmd_id} introuvable'}, status=404)

        # Idempotence — ne pas retraiter un paiement déjà confirmé
        if commande.statut == 'paye':
            return JsonResponse({'status': 'already_processed'}, status=200)

        # Marquer comme payée
        commande.statut = 'paye'
        commande.save()
        print(f"✅ Commande #{cmd_id} payée via Wave ({commande.total} XOF)")

        # ── Notification WhatsApp ────────────────────────────────────────────
        if WHATSAPP_ACTIF and commande.telephone:
            message = (
                f"✅ *Paiement Wave confirmé !*\n\n"
                f"📦 Commande #{commande.id}\n"
                f"👤 {commande.client_nom}\n"
                f"💰 *{commande.total:,.0f} XOF*\n\n"
                f"Votre commande est en cours de préparation.\n"
                f"Envoyez *facture* pour recevoir votre reçu PDF.\n\n"
                f"_Merci de votre confiance ! 🙏_\n"
                f"_StockProdCI — Abidjan_ 🇨🇮"
            )
            envoyer_whatsapp(commande.telephone, message)

            # Envoyer le PDF automatiquement
            try:
                pdf_bytes = generate_commande_pdf(commande, commande.lignes.all())
                envoyer_pdf_whatsapp(
                    commande.telephone,
                    pdf_bytes,
                    filename=f"Facture_{commande.id}.pdf",
                    caption=f"📄 Votre facture — Commande #{commande.id}"
                )
            except Exception as e:
                print(f"⚠ Erreur envoi PDF WhatsApp : {e}")

        return JsonResponse({'status': 'ok'}, status=200)

    except Exception as e:
        print(f"❌ Erreur traitement webhook Wave : {e}")
        return JsonResponse({'error': str(e)}, status=500)


# ─── 3. PAGES DE RETOUR ───────────────────────────────────────────────────────

@login_required
def wave_succes(request, cmd_id):
    """Page après paiement Wave réussi."""
    messages.success(
        request,
        f"✅ Paiement Wave reçu ! La commande #{cmd_id} est confirmée."
    )
    return redirect('detail_commande', cmd_id=cmd_id)


@login_required
def wave_echec(request, cmd_id):
    """Page après paiement Wave annulé ou échoué."""
    messages.error(
        request,
        f"❌ Paiement Wave annulé pour la commande #{cmd_id}. Réessayez quand vous voulez."
    )
    return redirect('detail_commande', cmd_id=cmd_id)
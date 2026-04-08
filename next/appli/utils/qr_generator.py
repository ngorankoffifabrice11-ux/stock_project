"""
Générateur de QR Code pour StockProdCI.

Stratégie :
  1. Utilise la lib `qrcode` si installée (pip install qrcode[pil])
  2. Sinon génère une URL vers l'API Google Charts (fonctionne sans install)

Usage dans views.py (inchangé) :
    from appli.utils.qr_generator import generate_qr_svg, qr_svg_to_base64
"""

import base64
import urllib.parse


# ─────────────────────────────────────────────────────────────────────────────
# 1. ESSAI AVEC LA LIB qrcode (recommandé — pip install qrcode[pil])
# ─────────────────────────────────────────────────────────────────────────────

def _generate_with_qrcode_lib(data: str, size: int) -> str | None:
    """Génère un vrai QR Code SVG via la lib qrcode. Retourne None si absente."""
    try:
        import qrcode
        import qrcode.image.svg
        import io

        qr = qrcode.QRCode(
            version=None,                          # Taille auto
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=10,
            border=4,
        )
        qr.add_data(data)
        qr.make(fit=True)

        img = qr.make_image(
            image_factory=qrcode.image.svg.SvgPathFillImage,
            fill_color="#0f172a",
            back_color="white",
        )

        buffer = io.BytesIO()
        img.save(buffer)
        svg_bytes = buffer.getvalue()

        # Ajouter width/height explicites
        svg_str = svg_bytes.decode('utf-8')
        svg_str = svg_str.replace('<svg ', f'<svg width="{size}" height="{size}" ', 1)
        return svg_str

    except ImportError:
        return None
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────────────
# 2. FALLBACK — API QR Code gratuite via URL (aucune install requise)
#    Utilise l'API de qrcode-monkey / goqr.me (fiable, gratuite, HTTPS)
# ─────────────────────────────────────────────────────────────────────────────

def _generate_via_api_url(data: str, size: int) -> str:
    """
    Retourne un SVG contenant une balise <image> qui charge le QR via API.
    Fonctionne sans aucune dépendance — le navigateur charge l'image.
    
    API utilisée : https://api.qrserver.com (goqr.me) — gratuite, sans clé.
    """
    encoded = urllib.parse.quote(data, safe='')
    api_url = f"https://api.qrserver.com/v1/create-qr-code/?size={size}x{size}&data={encoded}&format=svg&margin=10"

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"
     width="{size}" height="{size}" viewBox="0 0 {size} {size}">
  <rect width="{size}" height="{size}" fill="white"/>
  <image href="{api_url}" x="0" y="0" width="{size}" height="{size}"
         preserveAspectRatio="xMidYMid meet"/>
</svg>'''
    return svg


# ─────────────────────────────────────────────────────────────────────────────
# 3. API ALTERNATIVE — URL directe PNG encodée en base64
#    (meilleure compatibilité navigateur que SVG <image>)
# ─────────────────────────────────────────────────────────────────────────────

def generate_qr_image_url(data: str, size: int = 200) -> str:
    """
    Retourne directement l'URL de l'API QR pour usage dans <img src="...">.
    C'est la méthode la plus simple et la plus compatible.
    
    Exemple dans le template :
        <img src="{{ qr_url }}" width="200" height="200">
    """
    encoded = urllib.parse.quote(data, safe='')
    return f"https://api.qrserver.com/v1/create-qr-code/?size={size}x{size}&data={encoded}&format=png&margin=10"


# ─────────────────────────────────────────────────────────────────────────────
# 4. FONCTIONS PUBLIQUES (interface identique à l'ancienne version)
# ─────────────────────────────────────────────────────────────────────────────

def generate_qr_svg(data: str, size: int = 200,
                    fg_color: str = "#0f172a", bg_color: str = "#ffffff") -> str:
    """
    Génère un QR Code SVG scannable.
    Essaie d'abord la lib qrcode, sinon utilise l'API gratuite.
    """
    # Tentative 1 : lib locale
    result = _generate_with_qrcode_lib(data, size)
    if result:
        return result

    # Tentative 2 : API externe (toujours disponible)
    return _generate_via_api_url(data, size)


def qr_svg_to_base64(svg_string: str) -> str:
    """Convertit un SVG en data URI base64 pour <img src='data:...'>"""
    encoded = base64.b64encode(svg_string.encode('utf-8')).decode('utf-8')
    return f"data:image/svg+xml;base64,{encoded}"
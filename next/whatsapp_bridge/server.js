/**
 * Pont WhatsApp ↔ Django — StockProdCI
 * Paiement : Wave CI
 * IA : Groq (llama-3.1-8b-instant)
 *
 * Installation :
 *   npm install whatsapp-web.js qrcode-terminal axios express groq-sdk dotenv
 *
 * Créer .env dans ce dossier :
 *   DJANGO_URL=http://127.0.0.1:8000
 *   PORT=3000
 *   DJANGO_TOKEN=stockapp-secret-2026
 *   GROQ_API_KEY=gsk_ta_nouvelle_cle
 *   WAVE_API_KEY=wave_sn_prod_xxxxxxxxx
 *
 * Lancer : node server.js
 */

require('dotenv').config();

const { Client, LocalAuth, MessageMedia } = require('whatsapp-web.js');
const qrcode  = require('qrcode-terminal');
const axios   = require('axios');
const express = require('express');
const Groq    = require('groq-sdk');

// ─── CONFIGURATION ────────────────────────────────────────────────────────────
const DJANGO_URL   = process.env.DJANGO_URL   || 'http://127.0.0.1:8000';
const PORT         = process.env.PORT         || 3000;
const TOKEN        = process.env.DJANGO_TOKEN || 'stockapp-secret-2026';
const GROQ_KEY     = process.env.GROQ_API_KEY;
const WAVE_API_KEY = process.env.WAVE_API_KEY;

if (!GROQ_KEY)     console.warn('⚠️  GROQ_API_KEY manquante dans .env');
if (!WAVE_API_KEY) console.warn('⚠️  WAVE_API_KEY manquante dans .env');

const groq = new Groq({ apiKey: GROQ_KEY });

// ─── CLIENT WHATSAPP ──────────────────────────────────────────────────────────
const client = new Client({
    authStrategy: new LocalAuth({ clientId: 'stockProdCI' }),
    puppeteer: {
        headless: true,
        args: ['--no-sandbox', '--disable-setuid-sandbox']
    }
});

client.on('qr', qr => {
    console.log('\n📱 Scanne ce QR Code avec WhatsApp :\n');
    qrcode.generate(qr, { small: true });
});

client.on('ready',        () => console.log('✅ WhatsApp StockProdCI connecté !'));
client.on('auth_failure', () => console.error('❌ Échec authentification WhatsApp'));
client.on('disconnected', r  => console.warn('⚠️  Déconnecté :', r));

// ─── ANALYSE IA AVEC GROQ ─────────────────────────────────────────────────────
async function analyserIntentionIA(message) {
    try {
        const completion = await groq.chat.completions.create({
            model: 'llama-3.1-8b-instant',
            response_format: { type: 'json_object' },
            messages: [
                {
                    role: 'system',
                    content: `Tu es l'assistant de StockProdCI à Abidjan, Côte d'Ivoire.
Analyse le message du client et retourne UNIQUEMENT ce JSON :
{
  "intent": "commande" | "chat" | "inconnu",
  "produit": "nom du produit ou null",
  "quantite": nombre ou 1,
  "reponse_directe": "réponse courte en français ou null"
}
Règles :
- intent="commande" si le client veut acheter quelque chose
- intent="chat" si c'est une salutation ou question générale
- intent="inconnu" si incompréhensible`
                },
                { role: 'user', content: message }
            ]
        });

        return JSON.parse(completion.choices[0].message.content);
    } catch (e) {
        console.error('Erreur IA Groq :', e.message);
        return { intent: 'inconnu' };
    }
}

// ─── RÉCEPTION DES MESSAGES ───────────────────────────────────────────────────
client.on('message', async (msg) => {
    if (msg.from.endsWith('@g.us')) return;

    const telephone = msg.from.replace('@c.us', '');
    const texteRaw  = msg.body.trim();
    const texte     = texteRaw.toLowerCase();

    console.log(`📩 [${telephone}] : "${texteRaw}"`);

    // ── Mots-clés prioritaires (sans IA) ──────────────────────────────────
    if (texte === 'catalogue' || texte === 'stock') {
        return await handleCatalogue(msg);
    }
    if (texte === 'facture' || texte === 'mes commandes') {
        return await handleDerniereCommande(msg, telephone);
    }
    if (texte === 'aide' || texte === 'help' || texte === 'menu') {
        return await handleMenu(msg);
    }

    // ── Analyse par l'IA Groq ──────────────────────────────────────────────
    const analyse = await analyserIntentionIA(texteRaw);
    console.log(`  🤖 IA → intent="${analyse.intent}", produit="${analyse.produit}", qte=${analyse.quantite}`);

    if (analyse.intent === 'commande' && analyse.produit) {
        const cmdSimulee = `commande ${analyse.produit} ${analyse.quantite || 1}`;
        await handleCreerCommande(msg, telephone, cmdSimulee);
    } else if (analyse.intent === 'chat' && analyse.reponse_directe) {
        await msg.reply(analyse.reponse_directe);
    } else {
        await handleMenu(msg);
    }
});

// ─── MENU D'AIDE ──────────────────────────────────────────────────────────────
async function handleMenu(msg) {
    await msg.reply(
        `👋 *Bienvenue chez StockProdCI !* 🇨🇮\n\n` +
        `Commandes disponibles :\n\n` +
        `📦 *catalogue* — voir les produits avec images\n` +
        `🛒 *commande [produit] [quantité]* — passer une commande\n` +
        `📄 *facture* — recevoir votre dernière facture PDF\n\n` +
        `Ou décrivez ce que vous voulez :\n` +
        `_"Je veux 2 sacs de riz"_\n\n` +
        `💳 Paiement via *Wave CI* 🌊`
    );
}

// ─── CATALOGUE AVEC IMAGES ────────────────────────────────────────────────────
async function handleCatalogue(msg) {
    try {
        const res = await axios.get(`${DJANGO_URL}/api/whatsapp/catalogue/`, {
            headers: { 'X-WA-Token': TOKEN }
        });

        const produits = res.data.produits;

        if (!produits || produits.length === 0) {
            return await msg.reply('❌ Aucun produit disponible en ce moment.');
        }

        await msg.reply(
            `📦 *Catalogue StockProdCI*\n` +
            `${produits.length} produit(s) en stock\n\n` +
            `_Dites ce que vous voulez ou tapez :_\n` +
            `_*commande [produit] [quantité]*_`
        );

        for (const p of produits) {
            const caption = formatProduit(p);

            if (p.image_url) {
                try {
                    const media = await MessageMedia.fromUrl(p.image_url, {
                        unsafeMime: true
                    });
                    await client.sendMessage(msg.from, media, { caption });
                    console.log(`  📸 Image envoyée : ${p.nom}`);
                } catch (imgErr) {
                    console.log(`  ⚠️  Image échouée pour ${p.nom} — texte seul`);
                    await msg.reply(caption);
                }
            } else {
                await msg.reply(caption);
            }

            // Pause pour éviter le blocage WhatsApp
            await new Promise(r => setTimeout(r, 800));
        }

        await msg.reply(
            `✅ *Fin du catalogue*\n\n` +
            `Pour commander :\n` +
            `*commande [produit] [quantité]*\n` +
            `Exemple : *commande sac de riz 2*`
        );

    } catch (e) {
        await msg.reply('❌ Impossible de joindre le serveur. Réessayez plus tard.');
        console.error('Erreur catalogue :', e.message);
    }
}

// ─── FORMATER UN PRODUIT ──────────────────────────────────────────────────────
function formatProduit(p) {
    const stock = p.quantite_stock > p.seuil_alerte
        ? `✅ En stock (${p.quantite_stock} unités)`
        : p.quantite_stock > 0
            ? `⚠️ Stock limité (${p.quantite_stock} restants)`
            : `❌ Rupture de stock`;

    const categorie   = p.categorie   ? `🏷️ ${p.categorie}\n` : '';
    const description = p.description
        ? `📝 ${p.description.substring(0, 80)}${p.description.length > 80 ? '...' : ''}\n`
        : '';

    return (
        `━━━━━━━━━━━━━━━━━━━━\n` +
        `📦 *${p.nom}*\n` +
        `🔖 Réf : \`${p.reference}\`\n` +
        `${categorie}` +
        `💰 Prix : *${Number(p.prix_vente).toLocaleString('fr-FR')} XOF*\n` +
        `📊 ${stock}\n` +
        `${description}` +
        `━━━━━━━━━━━━━━━━━━━━`
    );
}

// ─── CRÉER UNE COMMANDE + LIEN WAVE ──────────────────────────────────────────
async function handleCreerCommande(msg, telephone, texte) {
    try {
        // 1. Créer la commande dans Django
        const res = await axios.post(
            `${DJANGO_URL}/api/whatsapp/commande/`,
            { telephone, texte_brut: texte },
            { headers: { 'X-WA-Token': TOKEN } }
        );

        if (!res.data.success) {
            return await msg.reply(`❌ ${res.data.message}`);
        }

        const { commande_id, produit, quantite, total } = res.data;
        const montantFinal = Math.round(total); // Wave exige un entier

        // 2. Générer le lien Wave
        if (WAVE_API_KEY) {
            try {
                const waveRes = await axios.post(
                    'https://api.wave.com/v1/checkout/sessions',
                    {
                        amount:               montantFinal,
                        currency:             'XOF',
                        error_url:            `${DJANGO_URL}/paiement/echec/${commande_id}/`,
                        success_url:          `${DJANGO_URL}/paiement/succes/${commande_id}/`,
                        backend_callback_url: `${DJANGO_URL}/api/paiement/wave-webhook/`,
                        client_reference_id:  `STK-${commande_id}`,
                        restrict_mobile:      false,
                    },
                    {
                        headers: {
                            'Authorization': `Bearer ${WAVE_API_KEY}`,
                            'Content-Type':  'application/json',
                        }
                    }
                );

                const urlPaiement = waveRes.data.wave_launch_url;

                if (urlPaiement) {
                    await msg.reply(
                        `✅ *Commande #${commande_id} enregistrée !*\n\n` +
                        `📦 ${produit} × ${quantite}\n` +
                        `💰 Total : *${montantFinal.toLocaleString('fr-FR')} XOF*\n\n` +
                        `🌊 *PAYER AVEC WAVE :*\n${urlPaiement}\n\n` +
                        `_L'application Wave s'ouvrira automatiquement._\n` +
                        `_Envoyez *facture* après paiement pour votre reçu._`
                    );
                } else {
                    throw new Error('URL Wave manquante dans la réponse');
                }

            } catch (waveErr) {
                console.error('Erreur Wave :', waveErr.response?.data || waveErr.message);
                // Commande créée mais Wave échoué → confirmer sans lien
                await msg.reply(
                    `✅ *Commande #${commande_id} enregistrée !*\n\n` +
                    `📦 ${produit} × ${quantite}\n` +
                    `💰 Total : *${montantFinal.toLocaleString('fr-FR')} XOF*\n\n` +
                    `⚠️ Lien Wave indisponible momentanément.\n` +
                    `Contactez-nous pour finaliser le paiement.\n\n` +
                    `_Envoyez *facture* pour votre reçu._`
                );
            }
        } else {
            // Wave non configuré → confirmation simple
            await msg.reply(
                `✅ *Commande #${commande_id} enregistrée !*\n\n` +
                `📦 ${produit} × ${quantite}\n` +
                `💰 Total : *${montantFinal.toLocaleString('fr-FR')} XOF*\n\n` +
                `_Envoyez *facture* pour votre reçu PDF._\n` +
                `_Merci de votre confiance ! 🙏_`
            );
        }

    } catch (e) {
        await msg.reply('❌ Erreur lors de la commande. Réessayez ou contactez-nous.');
        console.error('Erreur commande :', e.message);
    }
}

// ─── ENVOYER LA DERNIÈRE FACTURE PDF ─────────────────────────────────────────
async function handleDerniereCommande(msg, telephone) {
    try {
        const res = await axios.get(`${DJANGO_URL}/api/whatsapp/facture/`, {
            params:       { telephone },
            headers:      { 'X-WA-Token': TOKEN },
            responseType: 'arraybuffer'
        });

        const contentType = res.headers['content-type'] || '';

        if (contentType.includes('application/pdf')) {
            const b64   = Buffer.from(res.data).toString('base64');
            const media = new MessageMedia('application/pdf', b64, 'Facture_StockProdCI.pdf');
            await client.sendMessage(msg.from, media, {
                caption: '📄 Voici votre dernière facture StockProdCI. Merci ! 🙏'
            });
        } else {
            const data = JSON.parse(Buffer.from(res.data).toString('utf8'));
            await msg.reply(data.message || '❌ Aucune facture trouvée.');
        }

    } catch (e) {
        await msg.reply('❌ Aucune facture trouvée pour votre numéro.');
        console.error('Erreur facture :', e.message);
    }
}

// ─── SERVEUR EXPRESS (appelé par Django) ──────────────────────────────────────
const app = express();
app.use(express.json());

// Middleware token
app.use((req, res, next) => {
    if (req.headers['x-wa-token'] !== TOKEN) {
        return res.status(403).json({ error: 'Token invalide' });
    }
    next();
});

// Envoyer un message texte
app.post('/send', async (req, res) => {
    const { telephone, message } = req.body;
    if (!telephone || !message) {
        return res.status(400).json({ error: 'telephone et message requis' });
    }
    try {
        const chatId = telephone.replace(/\D/g, '') + '@c.us';
        await client.sendMessage(chatId, message);
        console.log(`📤 Message envoyé à ${telephone}`);
        res.json({ success: true });
    } catch (e) {
        res.status(500).json({ error: e.message });
    }
});

// Envoyer un PDF
app.post('/send-pdf', async (req, res) => {
    const { telephone, pdf_base64, filename, caption } = req.body;
    if (!telephone || !pdf_base64) {
        return res.status(400).json({ error: 'telephone et pdf_base64 requis' });
    }
    try {
        const chatId = telephone.replace(/\D/g, '') + '@c.us';
        const media  = new MessageMedia('application/pdf', pdf_base64, filename || 'facture.pdf');
        await client.sendMessage(chatId, media, { caption: caption || '' });
        console.log(`📤 PDF envoyé à ${telephone}`);
        res.json({ success: true });
    } catch (e) {
        res.status(500).json({ error: e.message });
    }
});

app.listen(PORT, () => {
    console.log(`🌐 Bridge StockProdCI actif sur http://localhost:${PORT}`);
});

// ─── DÉMARRAGE ────────────────────────────────────────────────────────────────
client.initialize();

/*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*/
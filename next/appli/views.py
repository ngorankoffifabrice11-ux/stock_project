from django.shortcuts import redirect, render, get_object_or_404
from django.db.models import Q, F, Sum, ExpressionWrapper, DecimalField, Count
from django.contrib import messages
from django.db import transaction
from django.utils import timezone
from datetime import timedelta
from django.http import HttpResponse
from django.core.paginator import Paginator
from django.contrib.auth.decorators import login_required
from appli.models import Categorie, Fournisseur, Produit, Transaction, Commande, LigneCommande
from appli.utils.qr_generator import generate_qr_svg, qr_svg_to_base64, generate_qr_image_url
from appli.utils.pdf_export import generate_commande_pdf, generate_stock_rapport_pdf
import calendar


# ═══════════════════════════════════════════════════════════════════
# 1. TABLEAU DE BORD
# ═══════════════════════════════════════════════════════════════════

@login_required
def index(request):
    stock = Produit.objects.all()
    total_produits   = stock.count()
    total_stock      = stock.aggregate(Sum('quantite_stock'))['quantite_stock__sum'] or 0
    valeur_achat_totale = stock.aggregate(
        total=Sum(ExpressionWrapper(F('quantite_stock') * F('prix_achat'), output_field=DecimalField()))
    )['total'] or 0
    valeur_vente_totale = stock.aggregate(
        total=Sum(ExpressionWrapper(F('quantite_stock') * F('prix_vente'), output_field=DecimalField()))
    )['total'] or 0
    alertes              = stock.filter(quantite_stock__lte=F('seuil_alerte'))
    flux_recents         = Transaction.objects.select_related('produit').order_by('-date')[:5]
    derniere_24h         = timezone.now() - timedelta(hours=24)
    total_mouvements_24h = Transaction.objects.filter(date__gte=derniere_24h).count()
    ca_total             = Commande.objects.filter(statut__in=['paye', 'livre']).aggregate(total=Sum('total'))['total'] or 0
    nb_commandes         = Commande.objects.count()
    nb_commandes_attente = Commande.objects.filter(statut='en_attente').count()
    commandes_recentes   = Commande.objects.order_by('-date_commande')[:5]

    jours, entrees_data, sorties_data = [], [], []
    for i in range(6, -1, -1):
        jour = timezone.now().date() - timedelta(days=i)
        jours.append(jour.strftime('%d/%m'))
        entrees_data.append(Transaction.objects.filter(date__date=jour, type='entree').aggregate(s=Sum('quantite'))['s'] or 0)
        sorties_data.append(Transaction.objects.filter(date__date=jour, type='sortie').aggregate(s=Sum('quantite'))['s'] or 0)

    return render(request, 'index.html', {
        'total_produits': total_produits, 'total_stock': total_stock,
        'valeur_achat_totale': valeur_achat_totale, 'valeur_vente_totale': valeur_vente_totale,
        'nb_alertes': alertes.count(), 'total_mouvements': total_mouvements_24h,
        'ca_total': ca_total, 'nb_commandes': nb_commandes, 'nb_commandes_attente': nb_commandes_attente,
        'produits': stock.order_by('-id')[:8], 'produits_alertes': alertes.order_by('quantite_stock')[:5],
        'flux_recents': flux_recents, 'commandes_recentes': commandes_recentes,
        'jours_labels': jours, 'entrees_data': entrees_data, 'sorties_data': sorties_data,
    })


# ═══════════════════════════════════════════════════════════════════
# 2. PRODUITS
# ═══════════════════════════════════════════════════════════════════

@login_required
def produit(request):
    article      = Produit.objects.select_related('categorie', 'fournisseur').all()
    q            = request.GET.get('q', '').strip()
    categorie_id = request.GET.get('categorie', '')
    if q:
        article = article.filter(Q(nom__icontains=q) | Q(reference__icontains=q) | Q(categorie__nom__icontains=q)).distinct()
    if categorie_id:
        article = article.filter(categorie_id=categorie_id)
    article   = article.order_by('-id')
    paginator = Paginator(article, 12)
    page_obj  = paginator.get_page(request.GET.get('page'))
    return render(request, 'produit.html', {
        'article': page_obj, 'page_obj': page_obj, 'q': q,
        'categorie_id': categorie_id, 'categories': Categorie.objects.all(),
        'total_count': paginator.count,
    })


@login_required
def detail(request, p_id):
    article      = get_object_or_404(Produit, id=p_id)
    qr_data      = f"StockProdCI | {article.nom} | Ref:{article.reference} | Prix:{article.prix_vente} XOF"
    qr_url       = generate_qr_image_url(qr_data, size=200)   # URL directe API — vrai QR scannable
    transactions = Transaction.objects.filter(produit=article).order_by('-date')[:10]
    return render(request, 'detail.html', {
        'article': article, 'qr_url': qr_url, 'transactions': transactions,
    })


@login_required
def qr_code_produit(request, p_id):
    article  = get_object_or_404(Produit, id=p_id)
    qr_data  = f"StockProdCI | {article.nom} | Ref:{article.reference} | Prix:{article.prix_vente} XOF"
    qr_svg   = generate_qr_svg(qr_data, size=400)
    response = HttpResponse(qr_svg, content_type='image/svg+xml')
    response['Content-Disposition'] = f'attachment; filename="QR_{article.reference}.svg"'
    return response


@login_required
def form(request):
    if request.method == 'POST':
        data = request.POST
        ref  = data.get('reference', '').strip()
        if not ref:
            messages.error(request, "La référence est obligatoire.")
            return render(request, 'form.html', {'categories': Categorie.objects.all(), 'fournisseurs': Fournisseur.objects.all(), 'data': data})
        if Produit.objects.filter(reference=ref).exists():
            messages.error(request, f"La référence « {ref} » est déjà utilisée.")
            return render(request, 'form.html', {'categories': Categorie.objects.all(), 'fournisseurs': Fournisseur.objects.all(), 'data': data})
        try:
            with transaction.atomic():
                cat_obj = None
                if data.get('nouvelle_categorie'):
                    cat_obj, _ = Categorie.objects.get_or_create(nom=data['nouvelle_categorie'].strip())
                elif data.get('categorie'):
                    cat_obj = Categorie.objects.get(id=data['categorie'])

                fourn_obj = None
                if data.get('nouveau_fournisseur'):
                    fourn_obj, _ = Fournisseur.objects.get_or_create(nom=data['nouveau_fournisseur'].strip())
                elif data.get('fournisseur'):
                    fourn_obj = Fournisseur.objects.get(id=data['fournisseur'])

                p = Produit.objects.create(
                    nom=data.get('nom', ''), reference=ref,
                    description=data.get('description', ''),
                    prix_achat=data.get('prix_achat') or 0,
                    prix_vente=data.get('prix_vente') or 0,
                    quantite_stock=0,
                    seuil_alerte=data.get('seuil_alerte') or 5,
                    image_url=data.get('image_url') or None,
                    categorie=cat_obj, fournisseur=fourn_obj,
                )
                qte = int(data.get('quantite_stock') or 0)
                if qte > 0:
                    Transaction.objects.create(produit=p, type='entree', quantite=qte, motif="Stock initial")
            messages.success(request, f"Produit « {p.nom} » créé avec succès !")
            return redirect('produit')
        except Exception as e:
            messages.error(request, f"Erreur : {e}")
    return render(request, 'form.html', {'categories': Categorie.objects.all(), 'fournisseurs': Fournisseur.objects.all()})


@login_required
def update(request, p_id):
    article = get_object_or_404(Produit, id=p_id)
    if request.method == 'POST':
        data = request.POST
        nouvelle_ref = data.get('reference', '').strip()
        if Produit.objects.filter(reference=nouvelle_ref).exclude(pk=p_id).exists():
            messages.error(request, f"La référence « {nouvelle_ref} » est déjà utilisée.")
            return render(request, 'update.html', {'article': article, 'categories': Categorie.objects.all(), 'fournisseurs': Fournisseur.objects.all()})
        article.nom            = data.get('nom', article.nom)
        article.reference      = nouvelle_ref
        article.prix_achat     = data.get('prix_achat') or article.prix_achat
        article.prix_vente     = data.get('prix_vente') or article.prix_vente
        article.quantite_stock = data.get('quantite_stock') or 0
        article.seuil_alerte   = data.get('seuil_alerte') or 5
        article.description    = data.get('description', '')
        article.image_url      = data.get('image_url') or None
        article.categorie      = Categorie.objects.get(id=data['categorie']) if data.get('categorie') else None
        article.fournisseur    = Fournisseur.objects.get(id=data['fournisseur']) if data.get('fournisseur') else None
        article.save()
        messages.success(request, f"Produit « {article.nom} » mis à jour.")
        return redirect('produit')
    return render(request, 'update.html', {'article': article, 'categories': Categorie.objects.all(), 'fournisseurs': Fournisseur.objects.all()})


@login_required
def delete(request, p_id):
    if request.method == 'POST':
        p = get_object_or_404(Produit, id=p_id)
        nom = p.nom
        p.delete()
        messages.success(request, f"Produit « {nom} » supprimé.")
    return redirect('produit')


# ═══════════════════════════════════════════════════════════════════
# 3. MOUVEMENTS DE STOCK
# ═══════════════════════════════════════════════════════════════════

@login_required
def mouvement(request):
    trans       = Transaction.objects.select_related('produit').all().order_by('-date')
    type_filtre = request.GET.get('type', '')
    if type_filtre in ('entree', 'sortie'):
        trans = trans.filter(type=type_filtre)
    page_obj = Paginator(trans, 20).get_page(request.GET.get('page'))
    return render(request, 'mouv.html', {'trans': page_obj, 'page_obj': page_obj, 'type_filtre': type_filtre})


@login_required
def transact(request):
    if request.method == 'POST':
        p_obj = get_object_or_404(Produit, id=request.POST.get('produit'))
        try:
            Transaction.objects.create(
                produit=p_obj, type=request.POST.get('type'),
                quantite=int(request.POST.get('quantite', 1)),
                motif=request.POST.get('motif', ''),
            )
            messages.success(request, "Mouvement enregistré avec succès.")
        except ValueError as e:
            messages.error(request, str(e))
        return redirect('mouv')
    return render(request, 'transact.html', {'produits': Produit.objects.all().order_by('nom')})


# ═══════════════════════════════════════════════════════════════════
# 4. PANIER
# ═══════════════════════════════════════════════════════════════════

@login_required
def ajouter_au_panier(request, p_id):
    p      = get_object_or_404(Produit, id=p_id)
    panier = request.session.get('panier', {})
    key    = str(p_id)
    actuel = panier.get(key, 0)
    if actuel + 1 > p.quantite_stock:
        messages.error(request, f"Stock insuffisant pour « {p.nom} » !")
    else:
        panier[key] = actuel + 1
        request.session['panier'] = panier
        messages.success(request, f"« {p.nom} » ajouté au panier.")
    return redirect('produit')


@login_required
def voir_panier(request):
    panier = request.session.get('panier', {})
    items, total = [], 0
    for pid, qte in panier.items():
        try:
            p  = Produit.objects.get(id=pid)
            st = p.prix_vente * qte
            total += st
            items.append({'produit': p, 'quantite': qte, 'sous_total': st})
        except Produit.DoesNotExist:
            continue
    return render(request, 'panier/voir_panier.html', {'items': items, 'total': total})


@login_required
def modifier_quantite(request, p_id):
    if request.method == 'POST':
        panier = request.session.get('panier', {})
        key    = str(p_id)
        if key in panier:
            action = request.POST.get('action')
            if action == 'plus':
                panier[key] += 1
            elif action == 'moins' and panier[key] > 1:
                panier[key] -= 1
            request.session['panier'] = panier
    return redirect('voir_panier')


@login_required
def supprimer_du_panier(request, p_id):
    panier = request.session.get('panier', {})
    panier.pop(str(p_id), None)
    request.session['panier'] = panier
    return redirect('voir_panier')


@login_required
def vider_panier(request):
    request.session['panier'] = {}
    return redirect('voir_panier')


# ═══════════════════════════════════════════════════════════════════
# 5. COMMANDES
# ═══════════════════════════════════════════════════════════════════

@login_required
def valider_commande(request):
    panier = request.session.get('panier', {})
    if request.method == 'POST' and panier:
        try:
            with transaction.atomic():
                cmd = Commande.objects.create(
                    client_nom=request.POST.get('client_nom', ''),
                    telephone=request.POST.get('telephone', ''),
                    adresse=request.POST.get('adresse', ''),
                    statut='en_attente',
                )
                total = 0
                for pid, qte in panier.items():
                    p = Produit.objects.get(id=pid)
                    LigneCommande.objects.create(commande=cmd, produit=p, quantite=qte, prix_unitaire=p.prix_vente)
                    Transaction.objects.create(produit=p, type='sortie', quantite=qte, motif=f"Vente Commande #{cmd.id}")
                    total += p.prix_vente * qte
                cmd.total = total
                cmd.save()
                request.session['panier'] = {}
                messages.success(request, f"Commande #{cmd.id} enregistrée !")
                return redirect('detail_commande', cmd_id=cmd.id)
        except Exception as e:
            messages.error(request, f"Erreur : {e}")
    return redirect('voir_panier')


@login_required
def liste_commandes(request):
    cmds   = Commande.objects.prefetch_related('lignes__produit').all().order_by('-date_commande')
    statut = request.GET.get('statut', '')
    q      = request.GET.get('q', '').strip()
    if statut: cmds = cmds.filter(statut=statut)
    if q:      cmds = cmds.filter(Q(client_nom__icontains=q) | Q(telephone__icontains=q))
    page_obj = Paginator(cmds, 15).get_page(request.GET.get('page'))
    return render(request, 'commande/liste_commandes.html', {
        'commandes': page_obj, 'page_obj': page_obj, 'statut': statut, 'q': q,
    })


@login_required
def detail_commande(request, cmd_id):
    commande  = get_object_or_404(Commande, id=cmd_id)
    lignes    = commande.lignes.all()
    qr_data   = f"StockProdCI | Commande #{commande.id} | {commande.client_nom} | {commande.total} XOF"
    qr_url    = generate_qr_image_url(qr_data, size=160)   # URL directe API — vrai QR scannable
    return render(request, 'commande/detail_commande.html', {
        'commande': commande, 'lignes': lignes, 'qr_url': qr_url,
    })


@login_required
def export_commande_pdf(request, cmd_id):
    commande = get_object_or_404(Commande, id=cmd_id)
    lignes   = commande.lignes.all()
    pdf      = generate_commande_pdf(commande, lignes)
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="Facture_{commande.id}.pdf"'
    return response


@login_required
def export_stock_pdf(request):
    produits  = Produit.objects.select_related('categorie').all().order_by('nom')
    stock     = Produit.objects.all()
    val_achat = stock.aggregate(
        total=Sum(ExpressionWrapper(F('quantite_stock') * F('prix_achat'), output_field=DecimalField()))
    )['total'] or 0
    stats = {
        'total_produits': stock.count(),
        'total_stock':    stock.aggregate(Sum('quantite_stock'))['quantite_stock__sum'] or 0,
        'valeur_achat':   val_achat,
        'nb_alertes':     stock.filter(quantite_stock__lte=F('seuil_alerte')).count(),
    }
    pdf      = generate_stock_rapport_pdf(produits, stats)
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="Rapport_Stock.pdf"'
    return response


@login_required
def valider_livraison(request, commande_id):
    cmd = get_object_or_404(Commande, id=commande_id)
    cmd.statut = 'livre'
    cmd.save()
    messages.success(request, f"Commande #{cmd.id} marquée comme livrée.")
    return redirect('liste_commandes')


@login_required
def annuler_commande(request, commande_id):
    if request.method == 'POST':
        cmd = get_object_or_404(Commande, id=commande_id)
        if cmd.statut != 'annule':
            cmd.statut = 'annule'
            cmd.save()
            messages.error(request, f"Commande #{cmd.id} annulée — stock réintégré automatiquement.")
        else:
            messages.warning(request, "Cette commande est déjà annulée.")
    return redirect('liste_commandes')


@login_required
def supprimer_commande(request, commande_id):
    if request.method == 'POST':
        cmd = get_object_or_404(Commande, id=commande_id)
        cmd.delete()
        messages.success(request, f"Commande #{commande_id} supprimée.")
    return redirect('liste_commandes')


# ═══════════════════════════════════════════════════════════════════
# 6. FOURNISSEURS
# ═══════════════════════════════════════════════════════════════════

@login_required
def liste_fournisseurs(request):
    q      = request.GET.get('q', '').strip()
    fourns = Fournisseur.objects.annotate(nb=Count('produits')).order_by('nom')
    if q:
        fourns = fourns.filter(Q(nom__icontains=q) | Q(email__icontains=q))
    return render(request, 'fournisseur/liste.html', {'fournisseurs': fourns, 'q': q})


@login_required
def creer_fournisseur(request):
    if request.method == 'POST':
        nom = request.POST.get('nom', '').strip()
        if not nom:
            messages.error(request, "Le nom est requis.")
        else:
            f = Fournisseur.objects.create(
                nom=nom,
                telephone=request.POST.get('telephone', ''),
                email=request.POST.get('email', ''),
                adresse=request.POST.get('adresse', ''),
            )
            messages.success(request, f"Fournisseur « {f.nom} » créé.")
            return redirect('liste_fournisseurs')
    return render(request, 'fournisseur/form.html', {'action': 'Créer', 'fournisseur': None})


@login_required
def modifier_fournisseur(request, f_id):
    fourn = get_object_or_404(Fournisseur, id=f_id)
    if request.method == 'POST':
        fourn.nom       = request.POST.get('nom', fourn.nom)
        fourn.telephone = request.POST.get('telephone', '')
        fourn.email     = request.POST.get('email', '')
        fourn.adresse   = request.POST.get('adresse', '')
        fourn.save()
        messages.success(request, f"Fournisseur « {fourn.nom} » mis à jour.")
        return redirect('liste_fournisseurs')
    return render(request, 'fournisseur/form.html', {'action': 'Modifier', 'fournisseur': fourn})


@login_required
def supprimer_fournisseur(request, f_id):
    if request.method == 'POST':
        fourn = get_object_or_404(Fournisseur, id=f_id)
        nom   = fourn.nom
        fourn.delete()
        messages.success(request, f"Fournisseur « {nom} » supprimé.")
    return redirect('liste_fournisseurs')


# ═══════════════════════════════════════════════════════════════════
# 7. CATÉGORIES
# ═══════════════════════════════════════════════════════════════════

@login_required
def liste_categories(request):
    cats = Categorie.objects.annotate(nb_produits=Count('produits')).order_by('nom')
    return render(request, 'categorie/liste.html', {'categories': cats})


@login_required
def creer_categorie(request):
    if request.method == 'POST':
        nom = request.POST.get('nom', '').strip()
        if not nom:
            messages.error(request, "Le nom est requis.")
        elif Categorie.objects.filter(nom__iexact=nom).exists():
            messages.error(request, f"La catégorie « {nom} » existe déjà.")
        else:
            c = Categorie.objects.create(nom=nom, description=request.POST.get('description', ''))
            messages.success(request, f"Catégorie « {c.nom} » créée.")
            return redirect('liste_categories')
    return render(request, 'categorie/form.html', {'action': 'Créer', 'categorie': None})


@login_required
def modifier_categorie(request, c_id):
    cat = get_object_or_404(Categorie, id=c_id)
    if request.method == 'POST':
        cat.nom         = request.POST.get('nom', cat.nom)
        cat.description = request.POST.get('description', '')
        cat.save()
        messages.success(request, f"Catégorie « {cat.nom} » mise à jour.")
        return redirect('liste_categories')
    return render(request, 'categorie/form.html', {'action': 'Modifier', 'categorie': cat})


@login_required
def supprimer_categorie(request, c_id):
    if request.method == 'POST':
        cat = get_object_or_404(Categorie, id=c_id)
        nom = cat.nom
        cat.delete()
        messages.success(request, f"Catégorie « {nom} » supprimée.")
    return redirect('liste_categories')


# ═══════════════════════════════════════════════════════════════════
# 8. RECHERCHE & STATISTIQUES
# ═══════════════════════════════════════════════════════════════════

@login_required
def recherche_globale(request):
    q        = request.GET.get('q', '').strip()
    produits = commandes = []
    if q:
        produits  = Produit.objects.filter(Q(nom__icontains=q) | Q(reference__icontains=q))[:10]
        commandes = Commande.objects.filter(Q(client_nom__icontains=q) | Q(telephone__icontains=q))[:6]
    return render(request, 'recherche.html', {'q': q, 'produits': produits, 'commandes': commandes})


@login_required
def statistiques(request):
    # Top 5 produits les plus vendus
    top_produits_qs = (
        LigneCommande.objects
        .values('produit__nom', 'produit__id')
        .annotate(total_vendu=Sum('quantite'))
        .order_by('-total_vendu')[:5]
    )
    top_produits_list = list(top_produits_qs)

    # Calcul du pourcentage pour chaque produit — directement en Python
    # Ainsi le template utilise {{ p.pourcentage_vendu }} sans widthratio ni .0
    max_vendu = top_produits_list[0]['total_vendu'] if top_produits_list else 1
    for p in top_produits_list:
        p['pourcentage_vendu'] = round((p['total_vendu'] / max_vendu) * 100, 1)

    # CA par mois sur 6 mois
    today = timezone.now().date()
    mois_labels, ca_mois = [], []
    for i in range(5, -1, -1):
        month = today.month - i
        year  = today.year
        while month <= 0:
            month += 12
            year  -= 1
        _, last_day = calendar.monthrange(year, month)
        debut = today.replace(year=year, month=month, day=1)
        fin   = today.replace(year=year, month=month, day=last_day)
        ca    = Commande.objects.filter(
            date_commande__date__gte=debut,
            date_commande__date__lte=fin,
            statut__in=['paye', 'livre'],
        ).aggregate(total=Sum('total'))['total'] or 0
        mois_labels.append(debut.strftime('%b %Y'))
        ca_mois.append(float(ca))

    # Répartition par catégorie
    cat_data_qs = (
        Produit.objects
        .values('categorie__nom')
        .annotate(
            nb=Count('id'),
            val=Sum(ExpressionWrapper(F('quantite_stock') * F('prix_vente'), output_field=DecimalField()))
        )
        .order_by('-nb')
    )
    cat_data_list = list(cat_data_qs)

    # Calcul du pourcentage pour chaque catégorie — directement en Python
    max_val = max((c['val'] or 0 for c in cat_data_list), default=1) or 1
    for c in cat_data_list:
        c['pourcentage_val'] = round(((c['val'] or 0) / max_val) * 100, 1)

    # Stats globales commandes
    total_ca    = Commande.objects.filter(statut__in=['paye', 'livre']).aggregate(t=Sum('total'))['t'] or 0
    total_cmd   = Commande.objects.count()
    nb_livre    = Commande.objects.filter(statut='livre').count()
    nb_annule   = Commande.objects.filter(statut='annule').count()
    nb_attente  = Commande.objects.filter(statut='en_attente').count()
    panier_moyen = round(float(total_ca) / total_cmd, 0) if total_cmd else 0

    return render(request, 'statistiques.html', {
        'top_produits':    top_produits_list,
        'max_vendu':       max_vendu,        # ← pour widthratio dans le template
        'mois_labels':     mois_labels,
        'ca_mois':         ca_mois,
        'cat_data':        cat_data_list,
        'max_val':         max_val,          # ← pour widthratio dans le template
        'total_ca':        total_ca,
        'panier_moyen':    panier_moyen,
        'taux_livraison':  nb_livre,
        'taux_annulation': nb_annule,
        'total_commandes': total_cmd,
        'nb_attente':      nb_attente,
    })
    
    
    
    
import json
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

@csrf_exempt
def wave_webhook(request):
    if request.method == 'POST':
        payload = json.loads(request.body)
        
        # Wave envoie l'événement 'checkout.session.completed'
        if payload.get('type') == 'checkout.session.completed':
            session = payload.get('data')
            ref_id = session.get('client_reference_id') # Ex: STK-45
            
            # Extraction de l'ID commande
            commande_id = ref_id.split('-')[1]
            
            # Mise à jour de la commande
            commande = Commande.objects.get(id=commande_id)
            commande.statut = 'COMMANDE PAYÉ'
            commande.save()
            
            return JsonResponse({'status': 'success'}, status=200)
            
    return JsonResponse({'status': 'bad request'}, status=400)
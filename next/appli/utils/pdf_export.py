"""
Export PDF des factures/commandes avec ReportLab.
"""
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm, mm
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_LEFT, TA_RIGHT, TA_CENTER
from reportlab.pdfgen import canvas
from io import BytesIO
import datetime


# Palette de couleurs
NOIR = colors.HexColor('#0f172a')
VERT = colors.HexColor('#10b981')
GRIS = colors.HexColor('#64748b')
GRIS_CLAIR = colors.HexColor('#f1f5f9')
ROUGE = colors.HexColor('#ef4444')
BLANC = colors.white


def generate_commande_pdf(commande, lignes) -> bytes:
    """Génère un PDF de facture pour une commande."""
    buffer = BytesIO()
    
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=2*cm,
        leftMargin=2*cm,
        topMargin=2*cm,
        bottomMargin=2*cm
    )
    
    styles = getSampleStyleSheet()
    
    # Styles personnalisés
    style_titre = ParagraphStyle(
        'Titre',
        parent=styles['Heading1'],
        fontSize=28,
        fontName='Helvetica-Bold',
        textColor=BLANC,
        spaceAfter=0,
    )
    style_sous_titre = ParagraphStyle(
        'SousTitre',
        parent=styles['Normal'],
        fontSize=8,
        fontName='Helvetica',
        textColor=colors.HexColor('#94a3b8'),
        spaceAfter=0,
    )
    style_label = ParagraphStyle(
        'Label',
        parent=styles['Normal'],
        fontSize=7,
        fontName='Helvetica-Bold',
        textColor=GRIS,
        spaceBefore=0,
        spaceAfter=2,
    )
    style_valeur = ParagraphStyle(
        'Valeur',
        parent=styles['Normal'],
        fontSize=11,
        fontName='Helvetica-Bold',
        textColor=NOIR,
    )
    style_normal = ParagraphStyle(
        'Normal2',
        parent=styles['Normal'],
        fontSize=9,
        fontName='Helvetica',
        textColor=NOIR,
    )
    style_footer = ParagraphStyle(
        'Footer',
        parent=styles['Normal'],
        fontSize=7,
        fontName='Helvetica',
        textColor=GRIS,
        alignment=TA_CENTER,
    )
    
    elements = []
    
    # === EN-TÊTE ===
    # Fond sombre simulé via une table
    header_data = [[
        Paragraph(f"FACTURE #{commande.id}", style_titre),
        Paragraph(f"StockProdCI", ParagraphStyle('logo', parent=styles['Normal'], fontSize=18, fontName='Helvetica-Bold', textColor=VERT, alignment=TA_RIGHT))
    ]]
    header_table = Table(header_data, colWidths=[10*cm, 7*cm])
    header_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), NOIR),
        ('PADDING', (0, 0), (-1, -1), 16),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ROUNDEDCORNERS', [8, 8, 8, 8]),
    ]))
    elements.append(header_table)
    
    # Sous-titre date
    date_str = commande.date_commande.strftime("%d/%m/%Y à %H:%M")
    elements.append(Spacer(1, 0.3*cm))
    date_data = [[Paragraph(f"Émise le {date_str}", style_sous_titre)]]
    date_tbl = Table(date_data, colWidths=[17*cm])
    date_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0,0),(-1,-1), NOIR),
        ('PADDING', (0,0),(-1,-1), [16, 0, 16, 12]),
        ('ROUNDEDCORNERS', [0, 0, 8, 8]),
    ]))
    elements.append(date_tbl)
    elements.append(Spacer(1, 0.8*cm))
    
    # === BADGE STATUT ===
    statut_map = {
        'en_attente': ('EN ATTENTE', colors.HexColor('#f59e0b')),
        'paye': ('PAYÉ', VERT),
        'livre': ('LIVRÉ', VERT),
        'annule': ('ANNULÉE', ROUGE),
    }
    statut_label, statut_color = statut_map.get(commande.statut, ('INCONNU', GRIS))
    
    statut_style = ParagraphStyle('statut', parent=styles['Normal'], fontSize=9, fontName='Helvetica-Bold', textColor=BLANC, alignment=TA_CENTER)
    statut_data = [[Paragraph(statut_label, statut_style)]]
    statut_tbl = Table(statut_data, colWidths=[4*cm])
    statut_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0,0),(-1,-1), statut_color),
        ('PADDING', (0,0),(-1,-1), 6),
        ('ROUNDEDCORNERS', [12, 12, 12, 12]),
    ]))
    elements.append(statut_tbl)
    elements.append(Spacer(1, 0.8*cm))
    
    # === INFOS CLIENT ===
    info_data = [
        [
            Paragraph("DESTINATAIRE", style_label),
            Paragraph("CONTACT", style_label),
            Paragraph("ADRESSE", style_label),
        ],
        [
            Paragraph(commande.client_nom.upper(), style_valeur),
            Paragraph(commande.telephone or '—', style_normal),
            Paragraph(commande.adresse or '—', style_normal),
        ]
    ]
    info_table = Table(info_data, colWidths=[6*cm, 5*cm, 6*cm])
    info_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), GRIS_CLAIR),
        ('PADDING', (0, 0), (-1, -1), 12),
        ('LINEAFTER', (0, 0), (1, -1), 0.5, colors.HexColor('#cbd5e1')),
        ('ROUNDEDCORNERS', [8, 8, 8, 8]),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ]))
    elements.append(info_table)
    elements.append(Spacer(1, 0.8*cm))
    
    # === TABLEAU DES ARTICLES ===
    elements.append(Paragraph("INVENTAIRE DES ARTICLES", ParagraphStyle(
        'section', parent=styles['Normal'], fontSize=7, fontName='Helvetica-Bold',
        textColor=GRIS, spaceBefore=4, spaceAfter=8
    )))
    
    # En-têtes
    table_headers = ['PRODUIT', 'RÉFÉRENCE', 'QTÉ', 'PRIX UNITAIRE', 'SOUS-TOTAL']
    header_style = ParagraphStyle('th', parent=styles['Normal'], fontSize=8, fontName='Helvetica-Bold', textColor=BLANC)
    
    table_data = [[Paragraph(h, header_style) for h in table_headers]]
    
    row_style_dark = ParagraphStyle('td_dark', parent=styles['Normal'], fontSize=9, fontName='Helvetica', textColor=NOIR)
    row_style_right = ParagraphStyle('td_right', parent=styles['Normal'], fontSize=9, fontName='Helvetica-Bold', textColor=NOIR, alignment=TA_RIGHT)
    row_style_center = ParagraphStyle('td_center', parent=styles['Normal'], fontSize=9, fontName='Helvetica-Bold', textColor=NOIR, alignment=TA_CENTER)
    
    for ligne in lignes:
        nom_produit = ligne.produit.nom if ligne.produit else "Produit supprimé"
        ref_produit = ligne.produit.reference if ligne.produit else "—"
        table_data.append([
            Paragraph(nom_produit.upper(), row_style_dark),
            Paragraph(ref_produit, ParagraphStyle('ref', parent=styles['Normal'], fontSize=8, fontName='Helvetica', textColor=GRIS)),
            Paragraph(str(ligne.quantite), row_style_center),
            Paragraph(f"{ligne.prix_unitaire} €", row_style_right),
            Paragraph(f"{ligne.total_ligne} €", row_style_right),
        ])
    
    col_widths = [5.5*cm, 3*cm, 2*cm, 3.5*cm, 3*cm]
    articles_table = Table(table_data, colWidths=col_widths, repeatRows=1)
    
    row_count = len(table_data)
    articles_style = [
        # Header
        ('BACKGROUND', (0, 0), (-1, 0), NOIR),
        ('PADDING', (0, 0), (-1, -1), 10),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [BLANC, GRIS_CLAIR]),
        ('LINEBELOW', (0, 0), (-1, 0), 1, VERT),
        ('LINEBELOW', (0, 1), (-1, -1), 0.3, colors.HexColor('#e2e8f0')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN', (2, 0), (2, -1), 'CENTER'),
        ('ALIGN', (3, 0), (4, -1), 'RIGHT'),
        ('ROUNDEDCORNERS', [6, 6, 6, 6]),
    ]
    articles_table.setStyle(TableStyle(articles_style))
    elements.append(articles_table)
    elements.append(Spacer(1, 0.8*cm))
    
    # === TOTAL ===
    total_style = ParagraphStyle('total_label', parent=styles['Normal'], fontSize=8, fontName='Helvetica-Bold', textColor=GRIS, alignment=TA_RIGHT)
    total_amount_style = ParagraphStyle('total_amount', parent=styles['Normal'], fontSize=24, fontName='Helvetica-Bold', textColor=NOIR, alignment=TA_RIGHT)
    
    total_data = [
        [Paragraph("MONTANT NET À PAYER", total_style)],
        [Paragraph(f"{commande.total} €", total_amount_style)],
        [Paragraph("Facturation hors taxes", ParagraphStyle('ht', parent=styles['Normal'], fontSize=7, fontName='Helvetica', textColor=GRIS, alignment=TA_RIGHT))],
    ]
    total_tbl = Table(total_data, colWidths=[17*cm])
    total_tbl.setStyle(TableStyle([
        ('PADDING', (0, 0), (-1, -1), 4),
        ('LINEABOVE', (0, 0), (-1, 0), 2, VERT),
    ]))
    elements.append(total_tbl)
    
    # === PIED DE PAGE ===
    elements.append(Spacer(1, 1*cm))
    elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor('#e2e8f0')))
    elements.append(Spacer(1, 0.3*cm))
    now = datetime.datetime.now().strftime("%d/%m/%Y à %H:%M")
    elements.append(Paragraph(
        f"Document généré par StockProdCI — Logiciel de Gestion Professionnel — {now}",
        style_footer
    ))
    
    doc.build(elements)
    return buffer.getvalue()


def generate_stock_rapport_pdf(produits, stats: dict) -> bytes:
    """Génère un rapport d'état du stock en PDF."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm)
    styles = getSampleStyleSheet()
    elements = []
    
    # Header
    now = datetime.datetime.now().strftime("%d/%m/%Y")
    header_data = [[
        Paragraph("RAPPORT DE STOCK", ParagraphStyle('h', parent=styles['Normal'], fontSize=22, fontName='Helvetica-Bold', textColor=BLANC)),
        Paragraph(f"StockProdCI\n{now}", ParagraphStyle('logo', parent=styles['Normal'], fontSize=10, fontName='Helvetica', textColor=colors.HexColor('#94a3b8'), alignment=TA_RIGHT))
    ]]
    header_tbl = Table(header_data, colWidths=[10*cm, 7*cm])
    header_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0,0),(-1,-1), NOIR),
        ('PADDING', (0,0),(-1,-1), 16),
        ('VALIGN', (0,0),(-1,-1), 'MIDDLE'),
        ('ROUNDEDCORNERS', [8,8,8,8]),
    ]))
    elements.append(header_tbl)
    elements.append(Spacer(1, 0.8*cm))
    
    # Statistiques
    stat_style = ParagraphStyle('stat_v', parent=styles['Normal'], fontSize=18, fontName='Helvetica-Bold', textColor=NOIR, alignment=TA_CENTER)
    stat_label = ParagraphStyle('stat_l', parent=styles['Normal'], fontSize=7, fontName='Helvetica-Bold', textColor=GRIS, alignment=TA_CENTER)
    
    stat_data = [[
        Paragraph(str(stats.get('total_produits', 0)), stat_style),
        Paragraph(str(stats.get('total_stock', 0)), stat_style),
        Paragraph(f"{stats.get('valeur_achat', 0)} €", stat_style),
        Paragraph(str(stats.get('nb_alertes', 0)), ParagraphStyle('alerte_v', parent=styles['Normal'], fontSize=18, fontName='Helvetica-Bold', textColor=ROUGE, alignment=TA_CENTER)),
    ], [
        Paragraph("ARTICLES", stat_label),
        Paragraph("TOTAL STOCK", stat_label),
        Paragraph("VALEUR D'ACHAT", stat_label),
        Paragraph("ALERTES", stat_label),
    ]]
    stat_tbl = Table(stat_data, colWidths=[4.25*cm]*4)
    stat_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0,0),(-1,-1), GRIS_CLAIR),
        ('PADDING', (0,0),(-1,-1), 12),
        ('LINEAFTER', (0,0),(2,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('ROUNDEDCORNERS', [8,8,8,8]),
        ('VALIGN', (0,0),(-1,-1), 'MIDDLE'),
    ]))
    elements.append(stat_tbl)
    elements.append(Spacer(1, 0.8*cm))
    
    # Tableau produits
    elements.append(Paragraph("LISTE DES PRODUITS", ParagraphStyle('sec', parent=styles['Normal'], fontSize=7, fontName='Helvetica-Bold', textColor=GRIS, spaceAfter=8)))
    
    th_style = ParagraphStyle('th', parent=styles['Normal'], fontSize=8, fontName='Helvetica-Bold', textColor=BLANC)
    td_style = ParagraphStyle('td', parent=styles['Normal'], fontSize=8, fontName='Helvetica', textColor=NOIR)
    td_right = ParagraphStyle('td_r', parent=styles['Normal'], fontSize=8, fontName='Helvetica', textColor=NOIR, alignment=TA_RIGHT)
    
    headers = ['PRODUIT', 'REF', 'CATÉGORIE', 'STOCK', 'SEUIL', 'PRIX VENTE', 'ÉTAT']
    prod_data = [[Paragraph(h, th_style) for h in headers]]
    
    for p in produits:
        etat = "⚠ ALERTE" if p.en_rupture else "✓ OK"
        etat_style = ParagraphStyle('etat', parent=styles['Normal'], fontSize=7, fontName='Helvetica-Bold', 
                                     textColor=ROUGE if p.en_rupture else VERT, alignment=TA_CENTER)
        prod_data.append([
            Paragraph(p.nom[:30], td_style),
            Paragraph(p.reference, ParagraphStyle('ref', parent=styles['Normal'], fontSize=7, fontName='Helvetica', textColor=GRIS)),
            Paragraph(p.categorie.nom if p.categorie else '—', td_style),
            Paragraph(str(p.quantite_stock), ParagraphStyle('stock', parent=styles['Normal'], fontSize=8, fontName='Helvetica-Bold', textColor=NOIR, alignment=TA_CENTER)),
            Paragraph(str(p.seuil_alerte), ParagraphStyle('seuil', parent=styles['Normal'], fontSize=8, fontName='Helvetica', textColor=GRIS, alignment=TA_CENTER)),
            Paragraph(f"{p.prix_vente} €", td_right),
            Paragraph(etat, etat_style),
        ])
    
    col_widths_prod = [4.5*cm, 2.5*cm, 3*cm, 1.5*cm, 1.5*cm, 2.5*cm, 1.5*cm]
    prod_table = Table(prod_data, colWidths=col_widths_prod, repeatRows=1)
    prod_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0),(-1,0), NOIR),
        ('PADDING', (0,0),(-1,-1), 8),
        ('ROWBACKGROUNDS', (0,1),(-1,-1), [BLANC, GRIS_CLAIR]),
        ('LINEBELOW', (0,0),(-1,0), 1, VERT),
        ('LINEBELOW', (0,1),(-1,-1), 0.3, colors.HexColor('#e2e8f0')),
        ('VALIGN', (0,0),(-1,-1), 'MIDDLE'),
        ('ALIGN', (3,0),(4,-1), 'CENTER'),
        ('ALIGN', (5,0),(6,-1), 'RIGHT'),
        ('ROUNDEDCORNERS', [6,6,6,6]),
    ]))
    elements.append(prod_table)
    
    elements.append(Spacer(1, 0.5*cm))
    elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor('#e2e8f0')))
    elements.append(Spacer(1, 0.3*cm))
    elements.append(Paragraph(
        f"Rapport généré par StockProdCI — {datetime.datetime.now().strftime('%d/%m/%Y à %H:%M')}",
        ParagraphStyle('foot', parent=styles['Normal'], fontSize=7, fontName='Helvetica', textColor=GRIS, alignment=TA_CENTER)
    ))
    
    doc.build(elements)
    return buffer.getvalue()

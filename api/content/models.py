from django.db import models


class HomeContent(models.Model):
    """Editable presentation copy for the storefront home page."""

    hero_eyebrow = models.CharField(
        max_length=80, default="Amante da Picanha"
    )
    hero_title_line1 = models.CharField(
        max_length=80, default="Acessórios personalizados"
    )
    hero_title_line2 = models.CharField(
        max_length=80, default="para churrasco"
    )
    cut_eyebrow = models.CharField(max_length=80, default="O corte")
    cut_title = models.CharField(max_length=120, default="O fio da lâmina.")
    cut_body = models.TextField(
        default=(
            "Do calcanhar, junto ao cabo, até a ponta, o fio desenha uma "
            "curva suave. Na aproximação, a faixa polida junto ao gume "
            "reflete a luz e destaca a linha de corte sobre a face "
            "texturizada da lâmina."
        )
    )
    cup_identity_eyebrow = models.CharField(
        max_length=80, default="O copo · Personalização"
    )
    cup_identity_title = models.CharField(
        max_length=120, default="Sua paixão em cada brinde."
    )
    cup_identity_body = models.TextField(
        default=(
            "A personalização leva para o copo aquilo que representa você. "
            "O escudo do seu time dá identidade à peça e torna cada "
            "encontro ao redor da churrasqueira ainda mais seu."
        )
    )
    profile_eyebrow = models.CharField(max_length=80, default="O perfil")
    profile_title = models.CharField(
        max_length=120, default="O dorso da faca."
    )
    profile_body = models.TextField(
        default=(
            "Vista de lado, a lâmina é larga junto ao cabo e se estreita em "
            "direção à ponta. A câmera revela o perfil, a espessura e os "
            "detalhes da versão escolhida."
        )
    )
    cup_set_eyebrow = models.CharField(
        max_length=80, default="O copo · Seu conjunto"
    )
    cup_set_title = models.CharField(
        max_length=120, default="Uma identidade, cada detalhe."
    )
    cup_set_body = models.TextField(
        default=(
            "Faca e copo compartilham a mesma inspiração. A personalização "
            "conecta as peças em um conjunto com a sua cara, para acompanhar "
            "seus churrascos ou presentear quem divide essa paixão."
        )
    )
    grip_eyebrow = models.CharField(max_length=80, default="A empunhadura")
    grip_title = models.CharField(
        max_length=120, default="Os detalhes do cabo."
    )
    grip_body = models.TextField(
        default=(
            "As cores, os materiais e os desenhos acompanham o contorno "
            "arredondado da empunhadura. Escolha um time para explorar sua "
            "personalização na lâmina e no cabo."
        )
    )
    scroll_cue = models.CharField(
        max_length=60, default="Role para explorar"
    )
    featured_title = models.CharField(max_length=80, default="Destaques")
    collection_note = models.CharField(
        max_length=200,
        default="Preços e disponibilidade sujeitos a confirmação.",
    )
    custom_order_title = models.CharField(
        max_length=120, default="Não encontrou o que procurava?"
    )
    custom_order_body = models.CharField(
        max_length=400,
        default=(
            "Fale com nossa equipe e encomende uma faca personalizada do seu "
            "jeito."
        ),
    )
    custom_order_cta_label = models.CharField(
        max_length=80, default="Encomendar faca personalizada"
    )
    custom_order_url = models.CharField(
        max_length=500,
        default=(
            "https://api.whatsapp.com/send?phone=5522981866809&text="
            "Ol%C3%A1!%20Gostaria%20de%20encomendar%20uma%20faca%20"
            "personalizada.%20Podem%20me%20ajudar%3F"
        ),
    )
    footer_brand = models.CharField(
        max_length=120, default="© Amante da Picanha"
    )
    footer_document = models.CharField(
        max_length=120, default="CNPJ 42.442.510/0001-57"
    )
    footer_about_prefix = models.CharField(
        max_length=120, default="Marca e fotos dos produtos do"
    )
    footer_about_link_label = models.CharField(
        max_length=120, default="site oficial da Amante da Picanha"
    )
    footer_about_url = models.CharField(
        max_length=500, default="https://www.amantedapicanha.com/"
    )
    footer_about_suffix = models.TextField(
        default=". Os preços desta apresentação são ilustrativos."
    )
    footer_contact_prefix = models.CharField(
        max_length=80, default="Atendimento por"
    )
    footer_whatsapp_label = models.CharField(
        max_length=120, default="WhatsApp (22) 98186-6809"
    )
    footer_whatsapp_url = models.CharField(
        max_length=500,
        default="https://api.whatsapp.com/send?phone=5522981866809",
    )
    footer_contact_email_prefix = models.CharField(
        max_length=80, default="ou pelo e-mail"
    )
    footer_email = models.CharField(
        max_length=254, default="carlao.a_oliveira@hotmail.com"
    )
    social_instagram_url = models.CharField(
        max_length=500,
        default="https://www.instagram.com/amante_da_picanha/",
    )
    social_facebook_url = models.CharField(
        max_length=500,
        default="https://www.facebook.com/amantedapicanha20",
    )
    social_whatsapp_url = models.CharField(
        max_length=500,
        default="https://api.whatsapp.com/send?phone=5522981866809",
    )
    version = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Home content v{self.version}"

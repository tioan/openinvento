"""The insurance report in the languages of the app.

The server writes the report, and it can't read the translations of the frontend. tests_report.py checks that all
languages have the same texts.
"""

from decimal import Decimal

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# Texts with _one and _other depend on a count.
_TEXTS = {
    "en": {
        "title": "Insurance report",
        "file_name": "insurance-report",
        "area": "Area",
        "in_area": "Area: {area}",
        "as_of": "As of {date}",
        "entered_by_hand": "Members of this inventory entered these details. This is not an appraisal.",
        "purchase": "Purchase value",
        "replacement": "Replacement value",
        "purchase_hint": "Pieces in stock at their purchase price with postage and discount, after refunds. Currencies aren’t converted.",
        "replacement_hint": "What buying the pieces in stock again would cost, as estimated by members. Currencies aren’t converted.",
        "lowest_hint": "Only articles whose pieces are worth at least {amount} together, whatever the currency.",
        "total": "Total",
        "total_of": "Total ({area})",
        "without_area": "Without an area",
        "articles_one": "{count} article",
        "articles_other": "{count} articles",
        "nothing": "There are no articles in stock for this report.",
        "photo": "Photo",
        "article": "Article",
        "place": "Place",
        "number": "Number",
        "serial_numbers": "Serial numbers",
        "bought": "Bought",
        "pieces": "Pieces",
        "each": "Per piece",
        "each_average": "{amount} on average",
        "value": "Value",
        "currency": "Currency",
        "notes": "Notes",
        "unknown": "Unknown",
        "at_least": "At least {amount}",
        "no_date": "without a date",
        "more_one": "and {count} more",
        "more_other": "and {count} more",
        "page": "Page {page} of {pages}",
        "missing_characters": "Some characters can’t be shown here. The CSV file has them.",
        "note_without_price": "Price unknown",
        "note_at_least": "The price of some pieces is unknown, they are missing in the value",
        "note_estimated": "Partly estimated: not every piece has a recorded price",
        "note_without_shares": "Without postage and discount",
        "note_without_replacement": "No replacement value entered",
        "sum_without_price_one": "{count} article without a known price. It isn’t in the total.",
        "sum_without_price_other": "{count} articles without a known price. They aren’t in the total.",
        "sum_at_least_one": "{count} article with pieces of unknown price. These pieces aren’t in the total.",
        "sum_at_least_other": "{count} articles with pieces of unknown price. These pieces aren’t in the total.",
        "sum_estimated_one": "{count} article partly estimated: the average of the known prices counts for all of its pieces.",
        "sum_estimated_other": "{count} articles partly estimated: the average of the known prices counts for all of their pieces.",
        "sum_without_shares_one": "{count} article without postage and discount, because another price in the same purchase is unknown.",
        "sum_without_shares_other": "{count} articles without postage and discount, because another price in the same purchase is unknown.",
        "sum_without_replacement_one": "{count} article without a replacement value. It isn’t in the total.",
        "sum_without_replacement_other": "{count} articles without a replacement value. They aren’t in the total.",
        "left_out_one": "Left out: {count} article below the lowest value, worth {amount}.",
        "left_out_other": "Left out: {count} articles below the lowest value, together worth {amount}.",
        "left_out_unknown_one": "Left out: {count} article whose value is unknown.",
        "left_out_unknown_other": "Left out: {count} articles whose value is unknown.",
    },
    "de": {
        "title": "Bericht für die Versicherung",
        "file_name": "versicherungsbericht",
        "area": "Bereich",
        "in_area": "Bereich: {area}",
        "as_of": "Stand: {date}",
        "entered_by_hand": "Mitglieder dieses Inventars haben diese Angaben eingetragen. Das ist kein Gutachten.",
        "purchase": "Wert zum Kaufpreis",
        "replacement": "Wiederbeschaffungswert",
        "purchase_hint": "Stücke auf Lager zum Kaufpreis mit Versand und Rabatt, nach Erstattungen. Währungen werden nicht umgerechnet.",
        "replacement_hint": "Was es kosten würde, die Stücke auf Lager neu zu kaufen, von Mitgliedern geschätzt. Währungen werden nicht umgerechnet.",
        "lowest_hint": "Nur Artikel, deren Stücke zusammen mindestens {amount} wert sind, egal in welcher Währung.",
        "total": "Summe",
        "total_of": "Summe ({area})",
        "without_area": "Ohne Bereich",
        "articles_one": "{count} Artikel",
        "articles_other": "{count} Artikel",
        "nothing": "Für diesen Bericht sind keine Artikel auf Lager.",
        "photo": "Foto",
        "article": "Artikel",
        "place": "Ort",
        "number": "Nummer",
        "serial_numbers": "Seriennummern",
        "bought": "Gekauft",
        "pieces": "Stück",
        "each": "Je Stück",
        "each_average": "{amount} im Schnitt",
        "value": "Wert",
        "currency": "Währung",
        "notes": "Hinweise",
        "unknown": "Unbekannt",
        "at_least": "Mindestens {amount}",
        "no_date": "ohne Datum",
        "more_one": "und {count} weitere",
        "more_other": "und {count} weitere",
        "page": "Seite {page} von {pages}",
        "missing_characters": "Einige Zeichen lassen sich hier nicht darstellen. In der CSV-Datei stehen sie.",
        "note_without_price": "Preis unbekannt",
        "note_at_least": "Der Preis einiger Stücke ist unbekannt, sie fehlen im Wert",
        "note_estimated": "Teilweise geschätzt: Nicht für jedes Stück ist ein Preis erfasst",
        "note_without_shares": "Ohne Versand und Rabatt",
        "note_without_replacement": "Kein Wiederbeschaffungswert eingetragen",
        "sum_without_price_one": "{count} Artikel ohne bekannten Preis. Er fehlt in der Summe.",
        "sum_without_price_other": "{count} Artikel ohne bekannten Preis. Sie fehlen in der Summe.",
        "sum_at_least_one": "{count} Artikel mit Stücken ohne bekannten Preis. Diese Stücke fehlen in der Summe.",
        "sum_at_least_other": "{count} Artikel mit Stücken ohne bekannten Preis. Diese Stücke fehlen in der Summe.",
        "sum_estimated_one": "{count} Artikel teilweise geschätzt: Für alle seine Stücke zählt der Durchschnitt der bekannten Preise.",
        "sum_estimated_other": "{count} Artikel teilweise geschätzt: Für alle ihre Stücke zählt der Durchschnitt der bekannten Preise.",
        "sum_without_shares_one": "{count} Artikel ohne Versand und Rabatt, weil ein anderer Preis im selben Einkauf unbekannt ist.",
        "sum_without_shares_other": "{count} Artikel ohne Versand und Rabatt, weil ein anderer Preis im selben Einkauf unbekannt ist.",
        "sum_without_replacement_one": "{count} Artikel ohne Wiederbeschaffungswert. Er fehlt in der Summe.",
        "sum_without_replacement_other": "{count} Artikel ohne Wiederbeschaffungswert. Sie fehlen in der Summe.",
        "left_out_one": "Weggelassen: {count} Artikel unter dem Mindestwert, {amount} wert.",
        "left_out_other": "Weggelassen: {count} Artikel unter dem Mindestwert, zusammen {amount} wert.",
        "left_out_unknown_one": "Weggelassen: {count} Artikel, dessen Wert unbekannt ist.",
        "left_out_unknown_other": "Weggelassen: {count} Artikel, deren Wert unbekannt ist.",
    },
    "es": {
        "title": "Informe para el seguro",
        "file_name": "informe-seguro",
        "area": "Área",
        "in_area": "Área: {area}",
        "as_of": "A fecha de {date}",
        "entered_by_hand": "Los miembros de este inventario introdujeron estos datos. No es una tasación.",
        "purchase": "Valor a precio de compra",
        "replacement": "Valor de reposición",
        "purchase_hint": "Unidades en existencias a su precio de compra con envío y descuento, tras los reembolsos. Las monedas no se convierten.",
        "replacement_hint": "Lo que costaría volver a comprar las unidades en existencias, según la estimación de los miembros. Las monedas no se convierten.",
        "lowest_hint": "Solo artículos cuyas unidades valen juntas al menos {amount}, sea cual sea la moneda.",
        "total": "Total",
        "total_of": "Total ({area})",
        "without_area": "Sin área",
        "articles_one": "{count} artículo",
        "articles_other": "{count} artículos",
        "nothing": "No hay artículos en existencias para este informe.",
        "photo": "Foto",
        "article": "Artículo",
        "place": "Lugar",
        "number": "Número",
        "serial_numbers": "Números de serie",
        "bought": "Comprado",
        "pieces": "Unidades",
        "each": "Por unidad",
        "each_average": "{amount} de media",
        "value": "Valor",
        "currency": "Moneda",
        "notes": "Notas",
        "unknown": "Desconocido",
        "at_least": "Al menos {amount}",
        "no_date": "sin fecha",
        "more_one": "y {count} más",
        "more_other": "y {count} más",
        "page": "Página {page} de {pages}",
        "missing_characters": "Algunos caracteres no se pueden mostrar aquí. Están en el archivo CSV.",
        "note_without_price": "Precio desconocido",
        "note_at_least": "Se desconoce el precio de algunas unidades, que faltan en el valor",
        "note_estimated": "Estimado en parte: no todas las unidades tienen un precio registrado",
        "note_without_shares": "Sin envío ni descuento",
        "note_without_replacement": "Sin valor de reposición introducido",
        "sum_without_price_one": "{count} artículo sin precio conocido. No está en el total.",
        "sum_without_price_other": "{count} artículos sin precio conocido. No están en el total.",
        "sum_at_least_one": "{count} artículo con unidades de precio desconocido. Esas unidades no están en el total.",
        "sum_at_least_other": "{count} artículos con unidades de precio desconocido. Esas unidades no están en el total.",
        "sum_estimated_one": "{count} artículo estimado en parte: la media de los precios conocidos cuenta para todas sus unidades.",
        "sum_estimated_other": "{count} artículos estimados en parte: la media de los precios conocidos cuenta para todas sus unidades.",
        "sum_without_shares_one": "{count} artículo sin envío ni descuento, porque se desconoce otro precio de la misma compra.",
        "sum_without_shares_other": "{count} artículos sin envío ni descuento, porque se desconoce otro precio de la misma compra.",
        "sum_without_replacement_one": "{count} artículo sin valor de reposición. No está en el total.",
        "sum_without_replacement_other": "{count} artículos sin valor de reposición. No están en el total.",
        "left_out_one": "Omitido: {count} artículo por debajo del valor mínimo, con un valor de {amount}.",
        "left_out_other": "Omitidos: {count} artículos por debajo del valor mínimo, con un valor conjunto de {amount}.",
        "left_out_unknown_one": "Omitido: {count} artículo de valor desconocido.",
        "left_out_unknown_other": "Omitidos: {count} artículos de valor desconocido.",
    },
    "fr": {
        "title": "Rapport pour l’assurance",
        "file_name": "rapport-assurance",
        "area": "Zone",
        "in_area": "Zone : {area}",
        "as_of": "État au {date}",
        "entered_by_hand": "Les membres de cet inventaire ont saisi ces données. Ce n’est pas une expertise.",
        "purchase": "Valeur au prix d’achat",
        "replacement": "Valeur de remplacement",
        "purchase_hint": "Exemplaires en stock à leur prix d’achat avec envoi et remise, après remboursements. Les devises ne sont pas converties.",
        "replacement_hint": "Ce que coûterait le rachat des exemplaires en stock, selon l’estimation des membres. Les devises ne sont pas converties.",
        "lowest_hint": "Seulement les articles dont les exemplaires valent ensemble au moins {amount}, quelle que soit la devise.",
        "total": "Total",
        "total_of": "Total ({area})",
        "without_area": "Sans zone",
        "articles_one": "{count} article",
        "articles_other": "{count} articles",
        "nothing": "Il n’y a aucun article en stock pour ce rapport.",
        "photo": "Photo",
        "article": "Article",
        "place": "Emplacement",
        "number": "Numéro",
        "serial_numbers": "Numéros de série",
        "bought": "Acheté",
        "pieces": "Nombre",
        "each": "Par exemplaire",
        "each_average": "{amount} en moyenne",
        "value": "Valeur",
        "currency": "Devise",
        "notes": "Remarques",
        "unknown": "Inconnue",
        "at_least": "Au moins {amount}",
        "no_date": "sans date",
        "more_one": "et {count} de plus",
        "more_other": "et {count} de plus",
        "page": "Page {page} sur {pages}",
        "missing_characters": "Certains caractères ne peuvent pas être affichés ici. Ils sont dans le fichier CSV.",
        "note_without_price": "Prix inconnu",
        "note_at_least": "Le prix de certains exemplaires est inconnu, ils manquent dans la valeur",
        "note_estimated": "Estimé en partie : tous les exemplaires n’ont pas de prix enregistré",
        "note_without_shares": "Sans envoi ni remise",
        "note_without_replacement": "Aucune valeur de remplacement saisie",
        "sum_without_price_one": "{count} article sans prix connu. Il n’est pas dans le total.",
        "sum_without_price_other": "{count} articles sans prix connu. Ils ne sont pas dans le total.",
        "sum_at_least_one": "{count} article avec des exemplaires au prix inconnu. Ces exemplaires ne sont pas dans le total.",
        "sum_at_least_other": "{count} articles avec des exemplaires au prix inconnu. Ces exemplaires ne sont pas dans le total.",
        "sum_estimated_one": "{count} article estimé en partie : la moyenne des prix connus compte pour tous ses exemplaires.",
        "sum_estimated_other": "{count} articles estimés en partie : la moyenne des prix connus compte pour tous leurs exemplaires.",
        "sum_without_shares_one": "{count} article sans envoi ni remise, car un autre prix du même achat est inconnu.",
        "sum_without_shares_other": "{count} articles sans envoi ni remise, car un autre prix du même achat est inconnu.",
        "sum_without_replacement_one": "{count} article sans valeur de remplacement. Il n’est pas dans le total.",
        "sum_without_replacement_other": "{count} articles sans valeur de remplacement. Ils ne sont pas dans le total.",
        "left_out_one": "Omis : {count} article en dessous de la valeur minimale, d’une valeur de {amount}.",
        "left_out_other": "Omis : {count} articles en dessous de la valeur minimale, d’une valeur totale de {amount}.",
        "left_out_unknown_one": "Omis : {count} article dont la valeur est inconnue.",
        "left_out_unknown_other": "Omis : {count} articles dont la valeur est inconnue.",
    },
}

LANGUAGES = tuple(_TEXTS)

# What separates thousands and decimals. French has a narrow space there, which stays on one line.
_SEPARATORS = {"en": (",", "."), "de": (".", ","), "es": (".", ","), "fr": ("\u202f", ",")}


class Texts:
    """Everything the report says, in one language."""

    def __init__(self, language):
        self.language = language
        self._texts = _TEXTS[language]

    def __call__(self, key, **params):
        return self._texts[key].format(**params)

    def counted(self, key, count, **params):
        # French counts 0 like 1. The report never says how many of something there are if there are none.
        return self(f"{key}_{'one' if count == 1 else 'other'}", count=self.number(count), **params)

    def number(self, value):
        thousands, decimals = _SEPARATORS[self.language]
        text = f"{value:,.2f}" if isinstance(value, Decimal) else f"{value:,}"
        return text.translate({ord(","): thousands, ord("."): decimals})

    def money(self, amount, currency):
        """With the code of the currency, because a $ could be from several countries."""
        return f"{self.number(amount)}\u00a0{currency}"

    def sums(self, amounts):
        """Amounts by currency. Nothing is converted, so they stay next to each other."""
        return " + ".join(self.money(amount, currency) for currency, amount in sorted(amounts.items()))

    def day(self, day):
        if self.language == "en":
            return f"{day.day} {_MONTHS[day.month - 1]} {day.year}"
        return f"{day:%d.%m.%Y}" if self.language == "de" else f"{day:%d/%m/%Y}"

"""Uma regra de e-mail só, para o lojista e para a cliente.

Eram duas, e divergiam em checagem: a do caminho da cliente - a que recebe
e-mail de pedido vindo da Nuvemshop - era a que NÃO olhava caractere de
controle. Estes testes existem para que as duas não voltem a se separar.
"""
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from apps.core.email_rules import clean_email
from apps.core.merchant_auth import normalize_email as merchant_email
from apps.customers.services import normalize_email as customer_email


class EmailRuleTests(SimpleTestCase):
    def test_normalizes_the_same_way_on_both_paths(self):
        for raw, expected in (
            ("  Joana@Example.COM  ", "joana@example.com"),
            ("ANA@LOJA.com.br", "ana@loja.com.br"),
        ):
            self.assertEqual(merchant_email(raw), expected)
            self.assertEqual(customer_email(raw), expected)

    def test_control_characters_inside_are_refused_on_both_paths(self):
        """A assimetria original: a cliente aceitava o que o lojista recusava."""
        for raw in ("joana\n@example.com", "a\tb@example.com", "jo\x00ana@example.com"):
            with self.assertRaises(ValidationError):
                merchant_email(raw)
            with self.assertRaises(ValueError):
                customer_email(raw)

    def test_whitespace_around_the_address_is_just_trimmed(self):
        """Controle NA BORDA some no strip e o e-mail é válido. É o certo:
        recusar aqui rejeitaria quem colou o endereço com quebra de linha."""
        self.assertEqual(merchant_email("joana@example.com\r\n"), "joana@example.com")
        self.assertEqual(customer_email("\t joana@example.com "), "joana@example.com")

    def test_each_path_keeps_its_own_exception_type(self):
        """Delegar não pode mudar o contrato de quem já chama."""
        with self.assertRaises(ValidationError):
            merchant_email("sem-arroba")
        with self.assertRaises(ValueError):
            customer_email("sem-arroba")

    def test_refuses_what_is_not_a_string_and_what_is_too_long(self):
        for bad in (None, 123, [], "a" * 250 + "@example.com"):
            with self.assertRaises(ValidationError):
                clean_email(bad)

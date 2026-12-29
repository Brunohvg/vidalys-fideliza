"""Normalização de e-mail. Regra ÚNICA, para o lojista e para a cliente.

Havia duas: uma em core.merchant_auth, que checava caractere de controle e
levantava ValidationError, e outra em customers.services, sem essa checagem e
levantando ValueError. A segunda é a que roda no caminho dos dados da cliente
- e-mail de pedido vindo da Nuvemshop, contato comprovado, elegibilidade de
cupom -, ou seja, a versão mais fraca estava justamente onde entra dado de
fora.

Duas implementações do mesmo conceito que divergem em CHECAGEM não são
redundância: são duas regras diferentes, e quem lê uma acha que conhece a
outra. Aqui é uma só; os dois módulos antigos continuam exportando o nome
que seus chamadores já usam, cada um com o tipo de exceção do seu contrato.
"""
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

MAX_LENGTH = 254


def clean_email(value):
    """Devolve o e-mail normalizado ou levanta ValidationError.

    Ordem de propósito: tipo, recorte e caixa, tamanho e caractere de
    controle, e só então o validador do Django. Checar comprimento antes
    evita jogar texto arbitrariamente grande no validador.
    """
    if not isinstance(value, str):
        raise ValidationError("E-mail inválido.")
    email = value.strip().casefold()
    if not email or len(email) > MAX_LENGTH or any(ord(char) < 32 for char in email):
        raise ValidationError("E-mail inválido.")
    validate_email(email)
    return email

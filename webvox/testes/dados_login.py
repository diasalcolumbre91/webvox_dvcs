"""Dados efêmeros dos formulários locais, compartilhados pelo teste e pelo servidor."""

from secrets import randbelow, token_hex


USER = "Ana+teste@example.invalid"
# Exercitar símbolos, espaço final e zero inicial sem guardar senhas ou códigos.
PASSWORD = f"A{token_hex(6)}!9 #x "
CODE = f"0{randbelow(100_000):05d}"
PREVIOUS_CODE = f"1{randbelow(100_000):05d}"

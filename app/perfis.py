from typing import Literal, get_args

# Atribuição simples de propósito: com a instrução `type` do Python 3.12, get_args devolve vazio.
# Mudar estas listas exige uma migração nova que recrie ck_usuarios_perfil_valido/ck_usuarios_area_valida;
# nem os testes (create_all) nem o alembic check detectam a divergência.
Perfil = Literal["administrador", "juridico", "solicitante"]
Area = Literal["comercial", "operacoes", "financeiro", "rh", "compliance"]

PERFIS: tuple[str, ...] = get_args(Perfil)
AREAS: tuple[str, ...] = get_args(Area)

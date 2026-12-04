"""Divisão dos participantes em lotes (um lote = uma mensagem na fila)."""


def em_blocos(itens, tamanho):
    itens = list(itens)
    return [itens[i:i + tamanho] for i in range(0, len(itens), tamanho)]

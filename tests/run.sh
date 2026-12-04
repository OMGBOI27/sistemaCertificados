#!/usr/bin/env bash
# Os dois serviços têm módulos com o mesmo nome (config, aws...), então rodam em processos separados.
cd "$(dirname "$0")/.." || exit 1
python3 tests/test_trabalhador.py && python3 tests/test_entrada.py

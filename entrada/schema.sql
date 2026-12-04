CREATE TABLE IF NOT EXISTS pedidos (
  id CHAR(36) NOT NULL PRIMARY KEY,
  chave_idempotencia VARCHAR(64) NOT NULL,
  hash_corpo CHAR(64) NOT NULL,
  evento VARCHAR(200) NOT NULL,
  total_participantes INT NOT NULL,
  total_lotes INT NOT NULL,
  lotes_concluidos INT NOT NULL DEFAULT 0,
  status VARCHAR(20) NOT NULL DEFAULT 'recebido',
  criado_em DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  concluido_em DATETIME(3) NULL,
  UNIQUE KEY uq_pedidos_chave (chave_idempotencia)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS lotes (
  pedido_id CHAR(36) NOT NULL,
  numero INT NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'pendente',
  processado_por VARCHAR(80) NULL,
  iniciado_em DATETIME(3) NULL,
  concluido_em DATETIME(3) NULL,
  PRIMARY KEY (pedido_id, numero)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS certificados (
  codigo_validacao VARCHAR(20) NOT NULL PRIMARY KEY,
  pedido_id CHAR(36) NOT NULL,
  participante_id VARCHAR(40) NOT NULL,
  nome VARCHAR(200) NOT NULL,
  s3_key VARCHAR(300) NOT NULL,
  emitido_em DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  UNIQUE KEY uq_cert_pedido_participante (pedido_id, participante_id),
  KEY idx_cert_emitido (emitido_em)
) ENGINE=InnoDB;

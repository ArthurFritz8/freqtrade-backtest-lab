# freqtrade-backtest-lab

Backtests de estratégias públicas do Freqtrade no GitHub Actions.

- Nenhuma estratégia é copiada para cá: cada trabalho baixa o arquivo do
  repositório original, num commit fixo listado em `jobs/`.
- Os dados de mercado (velas públicas da Binance) ficam na release
  `dados-v1`.
- Não há chaves, contas nem ordens: só `freqtrade backtesting` com a lista
  de mercados salva em `lab/markets_binance.json`.
- `lab/sitecustomize.py` traz ajustes de compatibilidade para estratégias
  escritas para numpy, pandas e Freqtrade antigos.

Para rodar um lote: Actions → backtest → Run workflow → nome do arquivo em
`jobs/`.

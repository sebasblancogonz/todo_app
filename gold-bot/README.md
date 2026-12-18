# gold-bot

Bot de scalping sobre oro (XAUUSD) para MetaTrader 5, con backtest sobre ticks reales.
Reproduce lo que se ve en los anuncios de "bots que multiplican una cuenta de 1 $":
abre de golpe varias posiciones de 0,01 lotes y las cierra todas a los pocos céntimos.

**El bot en vivo solo opera en cuentas demo**: comprueba el tipo de cuenta al arrancar
y se niega a continuar si es real. El backtest explica por qué.

## Resultado del backtest

Datos: ticks de Dukascopy de todo 2017 (15 millones de cotizaciones de 1 s), escalados
×3,2 para llevarlos al nivel de precio actual (~4000 $) y con spread fijo de 0,20 $.

**Preset `anuncio`** (1,14 $, sin stop loss, una posición por cada 0,80 $ de balance),
1000 cuentas abiertas en momentos aleatorios:

| Resultado | Cuentas |
|---|---|
| Llegan a 10,61 $ (lo que enseña el vídeo) | 23 (2,3 %) |
| Se queman antes | 977 (97,7 %) |
| Si se deja correr una semana sin retirar | 1000 quemadas de 1000 |

**Preset `prudente`** (1000 $, una posición, TP 2 $ / SL 2 $): 4911 operaciones,
44 % ganadoras, profit factor 0,82, cuenta a cero en un mes.

![Curva de balance](docs/prudente.png)

Con otros TP/SL (0,5 a 5 $) y con la señal invertida, el profit factor queda entre
0,50 y 0,90: nunca por encima de 1. La señal no tiene ventaja y cada operación paga
el spread, así que cuantas más operaciones, más rápido cae la cuenta.

Limitaciones: los datos son de 2017 reescalados, no de 2026; la resolución es de 1 s;
no se simulan deslizamiento ni rechazos de órdenes (ambos empeorarían el resultado).

## ¿Se puede mejorar la estadística?

`python research.py data/xau2017.npz --scale 3.2 --spread 0.20` lo comprueba:

| Forma de jugar la cuenta de 1,14 $ | Llegan a 10,61 $ |
|---|---|
| Cota teórica sin ventaja ni costes (1,14 / 10,61) | 10,7 % |
| Anuncio: muchas cestas pequeñas | 2,9 % |
| Anuncio con spread cero | 10,8 % |
| Jugada audaz: una sola apuesta de 1 posición | 9,8 % |

Sin una señal con ventaja real, ninguna gestión del dinero supera el 10,7 %, y el
valor esperado sigue siendo negativo. De 12 variantes de señal a menor frecuencia,
ninguna muestra ventaja estadísticamente significativa fuera de muestra.

## Uso

```bash
pip install -r requirements.txt
python -m pytest tests

# 1. Datos (≈2 GB de descarga, 55 MB ya convertidos)
git clone --depth 1 -b 2017 https://github.com/FX-Data/FX-Data-XAUUSD-DS data/raw2017
python prepare_data.py data/raw2017/XAUUSD data/xau2017.npz

# 2. Backtest
python run_backtest.py data/xau2017.npz --preset prudente --scale 3.2 --spread 0.20 --tp 2 --sl 2 --threshold 1.0
python run_backtest.py data/xau2017.npz --preset anuncio  --scale 3.2 --spread 0.20 --accounts 1000
```

Todos los parámetros de `goldbot/strategy.py` se pueden cambiar con `--nombre valor`
(`--mode reversal`, `--lookback_s 120`, `--fixed_positions 3`…).

### Con datos de tu bróker (Windows + MT5)

```bash
pip install MetaTrader5
python export_mt5_ticks.py XAUUSDm 2026-11-01 2026-12-01 data/ticks.csv
python prepare_data.py data/ticks.csv data/mi_broker.npz --format mt5
python run_backtest.py data/mi_broker.npz --preset prudente
```

### Bot en la cuenta demo (Windows + MT5)

1. Abre MetaTrader 5, inicia sesión en la cuenta **demo** y activa "Algo Trading".
2. Prueba primero sin enviar órdenes: `python live_mt5.py --symbol XAUUSDm --dry-run`
3. Operar en la demo: `python live_mt5.py --symbol XAUUSDm --tp 2 --sl 2 --threshold 1.0`

El TP y el SL viajan con cada orden. El bot para solo si el balance cae un 20 %
(`--max-loss`), y Ctrl+C cierra sus posiciones. `live_mt5.py` no se ha podido probar
fuera de Windows: valídalo con `--dry-run` antes de dejarlo operar.

## Estructura

| Fichero | Qué hace |
|---|---|
| `goldbot/strategy.py` | Señal, tamaño de la cesta y niveles de salida (compartido por backtest y bot) |
| `goldbot/backtest.py` | Motor de simulación con spread, apalancamiento y stop-out |
| `goldbot/data.py` | Conversión de ticks a cotizaciones de 1 s |
| `run_backtest.py` | CLI del backtest y gráfico |
| `research.py` | Jugada audaz, búsqueda de ventaja y efecto noche/día |
| `live_mt5.py` | Bot en vivo, solo demo |
| `export_mt5_ticks.py` | Descarga ticks de tu terminal MT5 |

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

### Búsqueda de una señal con 52 % de aciertos

`python search_edge.py` (necesita `data/xau2012.npz` … `data/xau2018.npz`) prueba 60
variantes de momentum/reversión y una señal por hora del día, con TP = SL, ajustando
en 2012-2015 y validando en 2016-2018.

Único candidato: **reversión tras un movimiento brusco** (ir en contra de un movimiento
de ≥ 2,5 desviaciones típicas en 5 o 30 minutos, TP = SL = 8 $).

| Spread supuesto | Entrenamiento | Validación |
|---|---|---|
| 0,20 $ fijo | 52,0 % (n = 7535) | 52,4 % (n = 1854, z = 2,0) |
| 0,40 $ fijo | 50,5 % | 51,6 % |
| Spread real de los ticks ×3,2 | 45,1 % | 47,8 % |

Supera el 50 % en los 7 años con spread de 0,20 $, pero la ventaja es del tamaño del
coste: desaparece si el spread se ensancha en esos momentos, que es lo habitual.
La señal por hora del día pasa de 50,9 % en entrenamiento a 48,4 % en validación.

### ¿Y en Bitcoin (opera en fin de semana)?

`python search_crypto.py search` repite la búsqueda con 4 años de BTCUSDT segundo a
segundo (72 variantes, entrenamiento 2022-2023, validación 2024-2025).

| Spread supuesto | Mejor variante en entrenamiento | Su validación |
|---|---|---|
| 0,02 % | 50,1 % | 48,7 % |
| 0,01 % | 50,6 % | 47,9 % |

Ninguna variante supera el 50 % en validación. La reversión que funcionaba en oro no
se traslada a Bitcoin. El EA puede correr en `BTCUSD` (con los parámetros en %) para
probar que funciona en fin de semana, pero sin ventaja esperada.

## Uso

```bash
pip install -r requirements.txt
python -m pytest tests

# 1. Datos (≈2 GB de descarga, 55 MB ya convertidos)
git clone --depth 1 -b XAUUSD-2017 https://github.com/FX-Data/FX-Data-XAUUSD-DS data/raw2017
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
3. Operar en la demo: `python live_mt5.py --symbol XAUUSDm`

Por defecto usa el preset `reversion` (ir en contra de un movimiento ≥ 10,7 $ en
5 minutos, TP = SL = 8 $, una posición de 0,01 lotes). Otros: `--preset reversion30`
y `--preset basico`. Los umbrales están calibrados para el oro en torno a 4000 $.

Da pocas señales: en el backtest, unas 3-7 al día de media, concentradas en momentos
de mucha volatilidad. Hacen falta semanas para juntar una muestra útil.

Cada señal queda en `out/live_log.csv` con el spread de ese instante, incluidas las
descartadas por spread > 0,40 $. El TP y el SL viajan con cada orden. El bot para solo
si el balance cae un 20 % (`--max-loss`), y Ctrl+C cierra sus posiciones.

El bucle está probado contra un MT5 simulado (`tests/test_live.py`), no contra un
terminal real: valídalo con `--dry-run` antes de dejarlo operar.

### En Mac: Expert Advisor en MQL5

La librería de Python solo existe para Windows. En Mac se usa
`mql5/GoldReversion.mq5`, la misma estrategia de reversión dentro de MetaTrader 5:

1. En MT5: **Archivo → Abrir carpeta de datos**, y copia `GoldReversion.mq5` en `MQL5/Experts`.
2. Abre MetaEditor (F4), abre el fichero y compílalo (F7).
3. Con la cuenta **demo** iniciada, arrastra `GoldReversion` desde el Navegador a un
   gráfico de `XAUUSDm`, marca "Permitir Algo Trading" y activa el botón **Algo Trading**.
4. Para empezar, pon `Solo registrar senales, sin operar` en `true`.

Para otros activos, activa `Umbral, TP, SL y spread en % del precio` y da los valores
en porcentaje (el preset del oro equivale a 0,27 / 0,20 / 0,20 y spread máximo 0,01).

El estado se ve en la esquina del gráfico, los mensajes en la pestaña **Expertos** y
cada señal en `MQL5/Files/goldbot_log.csv`. Se niega a arrancar en una cuenta real.
Al quitarlo del gráfico no cierra las posiciones: su TP y SL siguen en el bróker.

También se puede probar en el **Probador de estrategias** (Ctrl+R) con el modelo
"Cada tick basado en ticks reales": usa los ticks y el spread históricos de tu bróker.

No se ha podido compilar ni ejecutar aquí; si MetaEditor da algún error, hay que corregirlo.

## Estructura

| Fichero | Qué hace |
|---|---|
| `goldbot/strategy.py` | Señal, tamaño de la cesta y niveles de salida (compartido por backtest y bot) |
| `goldbot/backtest.py` | Motor de simulación con spread, apalancamiento y stop-out |
| `goldbot/data.py` | Conversión de ticks a cotizaciones de 1 s |
| `run_backtest.py` | CLI del backtest y gráfico |
| `research.py` | Jugada audaz, búsqueda de ventaja y efecto noche/día |
| `search_edge.py` | Búsqueda de señales con validación en años no vistos |
| `search_crypto.py` | La misma búsqueda sobre Bitcoin |
| `live_mt5.py` | Bot en vivo en Python (Windows), solo demo |
| `mql5/GoldReversion.mq5` | El mismo bot como Expert Advisor (Mac y Windows), solo demo |
| `export_mt5_ticks.py` | Descarga ticks de tu terminal MT5 |

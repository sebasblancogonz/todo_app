//+------------------------------------------------------------------+
//| GoldReversion.mq5                                                |
//| Port a MQL5 de gold-bot/live_mt5.py (preset "reversion").        |
//|                                                                  |
//| Cuando el precio se mueve InpThreshold USD o mas en              |
//| InpLookbackSec segundos, entra EN CONTRA del movimiento con      |
//| TP y SL fijos. SOLO opera en cuentas demo (y en el Probador).    |
//|                                                                  |
//| Fichero sin acentos a proposito, para evitar problemas de        |
//| codificacion en MetaEditor.                                      |
//+------------------------------------------------------------------+
#property copyright "gold-bot"
#property version   "1.10"
#property description "Reversion tras un movimiento brusco. Solo cuentas demo."

#include <Trade/Trade.mqh>

enum ENUM_SIGNAL_MODE
  {
   GB_REVERSAL = 0,   // Reversion (en contra del movimiento)
   GB_MOMENTUM = 1    // Momentum (a favor del movimiento)
  };

input group "Senal"
input bool             InpPercent     = false;         // Umbral, TP, SL y spread en % del precio (false = USD)
input ENUM_SIGNAL_MODE InpMode        = GB_REVERSAL; // Modo
input int              InpLookbackSec = 300;           // Ventana del movimiento (segundos)
input double           InpThreshold   = 10.7;          // Movimiento minimo para entrar
input double           InpMaxSpread   = 0.40;          // Spread maximo para entrar

input group "Salida"
input double           InpTP          = 8.0;           // Take profit (distancia)
input double           InpSL          = 8.0;           // Stop loss (distancia, 0 = sin SL)
input int              InpMaxHoldSec  = 0;             // Tiempo maximo en posicion (s, 0 = sin limite)
input int              InpCooldownSec = 30;            // Pausa tras cerrar (segundos)

input group "Tamano y seguridad"
input double           InpLot         = 0.01;          // Lotes por posicion
input int              InpPositions   = 1;             // Posiciones por entrada
input double           InpMaxLoss     = 0.20;          // Parar si el balance cae esta fraccion
input bool             InpDryRun      = false;         // Solo registrar senales, sin operar
input long             InpMagic       = 20261218;      // Numero magico
input string           InpLogFile     = "goldbot_log.csv"; // CSV en MQL5/Files

CTrade   trade;

// Buffer circular con el ultimo precio medio de cada segundo.
datetime g_time[];
double   g_mid[];
int      g_cap   = 0;
int      g_head  = 0;      // indice de la muestra mas antigua
int      g_count = 0;

bool     g_inBasket   = false;
bool     g_stopped    = false;
datetime g_openedAt   = 0;
datetime g_nextEntry  = 0;
double   g_startBalance = 0.0;
double   g_lastBalance  = 0.0;
int      g_wins   = 0;
int      g_closed = 0;

//+------------------------------------------------------------------+
int OnInit()
  {
   bool tester = (bool)MQLInfoInteger(MQL_TESTER);
   if(!tester && AccountInfoInteger(ACCOUNT_TRADE_MODE) != ACCOUNT_TRADE_MODE_DEMO)
     {
      Alert("GoldReversion: esta cuenta NO es demo. El bot se niega a operar con dinero real.");
      return(INIT_FAILED);
     }
   if(InpLookbackSec < 1 || InpThreshold <= 0 || InpTP <= 0 || InpSL < 0 || InpPositions < 1)
     {
      Print("GoldReversion: parametros incorrectos.");
      return(INIT_PARAMETERS_INCORRECT);
     }
   if(InpLot < SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN))
     {
      Print("GoldReversion: lote menor que el minimo del simbolo (",
            DoubleToString(SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN), 2), ").");
      return(INIT_PARAMETERS_INCORRECT);
     }

   g_cap = InpLookbackSec + 16;
   ArrayResize(g_time, g_cap);
   ArrayResize(g_mid, g_cap);
   g_head = 0;
   g_count = 0;

   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(30);
   trade.SetTypeFillingBySymbol(_Symbol);

   g_startBalance = AccountInfoDouble(ACCOUNT_BALANCE);
   g_lastBalance  = g_startBalance;
   datetime opened = 0;
   g_inBasket = (CountPositions(opened) > 0);
   g_openedAt = opened;
   g_stopped  = false;

   PrintFormat("GoldReversion iniciado en %s. Balance %.2f. Movimiento >= %.2f %s en %d s, TP %.2f, SL %.2f%s",
               _Symbol, g_startBalance, InpThreshold, InpPercent ? "%" : "USD", InpLookbackSec, InpTP, InpSL,
               InpDryRun ? " [SIN OPERAR]" : "");
   EventSetTimer(1);
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   // No se cierran posiciones: su TP y SL siguen activos en el broker.
   EventKillTimer();
   Comment("");
  }

void OnTick()  { Process(); }
void OnTimer() { Process(); }

//+------------------------------------------------------------------+
//| Posiciones de este bot en este simbolo; devuelve la mas antigua. |
//+------------------------------------------------------------------+
int CountPositions(datetime &opened)
  {
   int n = 0;
   opened = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol || PositionGetInteger(POSITION_MAGIC) != InpMagic)
         continue;
      n++;
      datetime t = (datetime)PositionGetInteger(POSITION_TIME);
      if(opened == 0 || t < opened)
         opened = t;
     }
   return(n);
  }

//+------------------------------------------------------------------+
void CloseAll()
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol || PositionGetInteger(POSITION_MAGIC) != InpMagic)
         continue;
      if(!trade.PositionClose(ticket))
         PrintFormat("No se pudo cerrar la posicion %I64u: %s", ticket, trade.ResultRetcodeDescription());
     }
  }

//+------------------------------------------------------------------+
//| Guarda el precio medio del segundo actual y descarta lo antiguo. |
//+------------------------------------------------------------------+
void PushSample(const datetime now, const double mid)
  {
   if(g_count > 0)
     {
      int last = (g_head + g_count - 1) % g_cap;
      if(g_time[last] == now)
        {
         g_mid[last] = mid;   // mismo segundo: nos quedamos con el ultimo precio
         return;
        }
     }
   if(g_count == g_cap)
     {
      g_head = (g_head + 1) % g_cap;
      g_count--;
     }
   int pos = (g_head + g_count) % g_cap;
   g_time[pos] = now;
   g_mid[pos]  = mid;
   g_count++;
   // La muestra mas antigua debe quedar dentro de la ventana.
   while(g_count > 1 && g_time[g_head] < now - InpLookbackSec)
     {
      g_head = (g_head + 1) % g_cap;
      g_count--;
     }
  }

//+------------------------------------------------------------------+
void LogRow(const string evento, const string lado = "", const double precio = 0.0,
            const double spread = 0.0, const double movimiento = 0.0,
            const int posiciones = 0, const string resultado = "")
  {
   int h = FileOpen(InpLogFile, FILE_READ | FILE_WRITE | FILE_CSV | FILE_ANSI | FILE_SHARE_READ, ',');
   if(h == INVALID_HANDLE)
     {
      Print("No se pudo abrir ", InpLogFile, ": error ", GetLastError());
      return;
     }
   if(FileSize(h) == 0)
      FileWrite(h, "hora", "evento", "lado", "precio", "spread", "movimiento", "posiciones", "resultado", "balance");
   FileSeek(h, 0, SEEK_END);
   FileWrite(h, TimeToString(TimeCurrent(), TIME_DATE | TIME_SECONDS), evento, lado,
             DoubleToString(precio, _Digits), DoubleToString(spread, 3), DoubleToString(movimiento, 2),
             IntegerToString(posiciones), resultado,
             DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE), 2));
   FileClose(h);
  }

//+------------------------------------------------------------------+
void ShowStatus(const double move, const double spread, const bool windowFull,
                const double threshold, const double maxSpread)
  {
   string rate = (g_closed > 0) ? StringFormat("%d/%d (%.0f %%)", g_wins, g_closed, 100.0 * g_wins / g_closed) : "-";
   Comment(StringFormat("GoldReversion%s\nMovimiento en %d s: %+.2f (umbral %.2f)%s\nSpread: %.2f (max %.2f)\nAciertos: %s\nBalance: %.2f (%+.2f)",
                        InpDryRun ? " [SIN OPERAR]" : "",
                        InpLookbackSec, move, threshold, windowFull ? "" : "  [llenando ventana]",
                        spread, maxSpread, rate,
                        AccountInfoDouble(ACCOUNT_BALANCE),
                        AccountInfoDouble(ACCOUNT_BALANCE) - g_startBalance));
  }

//+------------------------------------------------------------------+
void Process()
  {
   if(g_stopped)
      return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.bid <= 0 || tick.ask <= 0)
      return;
   datetime now   = TimeCurrent();
   double   mid   = (tick.bid + tick.ask) / 2.0;
   double   spread = tick.ask - tick.bid;
   PushSample(now, mid);

   // Con InpPercent los parametros son % del precio actual; si no, unidades de precio.
   double unit      = InpPercent ? mid / 100.0 : 1.0;
   double threshold = InpThreshold * unit;
   double maxSpread = InpMaxSpread * unit;
   double tpDist    = InpTP * unit;
   double slDist    = InpSL * unit;

   double move = mid - g_mid[g_head];
   bool   windowFull = (g_count > 1 && (now - g_time[g_head]) >= (long)(0.9 * InpLookbackSec));
   ShowStatus(move, spread, windowFull, threshold, maxSpread);

   // --- Con posiciones abiertas: solo vigilar el tiempo maximo ---------------
   datetime opened = 0;
   int nOpen = CountPositions(opened);
   if(nOpen > 0)
     {
      g_inBasket = true;
      if(InpMaxHoldSec > 0 && now - opened > InpMaxHoldSec)
        {
         Print("Tiempo maximo agotado: cierro las posiciones.");
         CloseAll();
        }
      return;
     }

   // --- Las posiciones se acaban de cerrar (TP, SL o tiempo) -----------------
   if(g_inBasket)
     {
      if(now - g_openedAt < 2)
         return;   // margen para que la posicion recien abierta aparezca
      double bal = AccountInfoDouble(ACCOUNT_BALANCE);
      double pnl = bal - g_lastBalance;
      g_closed++;
      if(pnl > 0)
         g_wins++;
      PrintFormat("Cerrada: %+.2f. Balance %.2f (%+.2f). Aciertos %d/%d (%.0f %%)",
                  pnl, bal, bal - g_startBalance, g_wins, g_closed, 100.0 * g_wins / g_closed);
      LogRow("cierre", "", 0.0, 0.0, 0.0, 0, DoubleToString(pnl, 2));
      g_inBasket    = false;
      g_lastBalance = bal;
      g_nextEntry   = now + InpCooldownSec;
      if(bal <= g_startBalance * (1.0 - InpMaxLoss))
        {
         Print("Limite de perdida alcanzado: el bot deja de operar.");
         g_stopped = true;
         return;
        }
     }

   // --- Senal ----------------------------------------------------------------
   if(now < g_nextEntry || !windowFull || MathAbs(move) < threshold)
      return;
   int side = (move > 0) ? 1 : -1;
   if(InpMode == GB_REVERSAL)
      side = -side;
   string lado  = (side > 0) ? "COMPRA" : "VENTA";
   double entry = (side > 0) ? tick.ask : tick.bid;

   if(spread > maxSpread)
     {
      PrintFormat("Senal de %s descartada: spread %.2f > %.2f", lado, spread, maxSpread);
      LogRow("descartada_spread", lado, entry, spread, move);
      g_nextEntry = now + 10;
      return;
     }

   // Reducir el numero de posiciones si no hay margen libre.
   int    n = InpPositions;
   double margin = 0.0;
   if(OrderCalcMargin(side > 0 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL, _Symbol, InpLot, entry, margin) && margin > 0)
     {
      double freeMargin = AccountInfoDouble(ACCOUNT_MARGIN_FREE);
      while(n > 0 && n * margin > freeMargin)
         n--;
     }
   if(n == 0)
     {
      Print("Margen insuficiente para abrir una posicion: el bot deja de operar.");
      g_stopped = true;
      return;
     }

   double tp = NormalizeDouble(entry + side * tpDist, _Digits);
   double sl = (InpSL > 0) ? NormalizeDouble(entry - side * slDist, _Digits) : 0.0;
   PrintFormat("%s x%d a %s (movimiento %+.2f, spread %.2f)  tp %s  sl %s",
               lado, n, DoubleToString(entry, _Digits), move, spread,
               DoubleToString(tp, _Digits), DoubleToString(sl, _Digits));

   if(InpDryRun)
     {
      LogRow("senal_simulada", lado, entry, spread, move, n);
      g_nextEntry = now + MathMax(InpCooldownSec, 30);
      return;
     }

   int sent = 0;
   for(int i = 0; i < n; i++)
     {
      bool ok = (side > 0) ? trade.Buy(InpLot, _Symbol, 0.0, sl, tp, "goldbot")
                           : trade.Sell(InpLot, _Symbol, 0.0, sl, tp, "goldbot");
      uint rc = trade.ResultRetcode();
      if(ok && (rc == TRADE_RETCODE_DONE || rc == TRADE_RETCODE_DONE_PARTIAL || rc == TRADE_RETCODE_PLACED))
         sent++;
      else
         PrintFormat("Orden rechazada: %u %s", rc, trade.ResultRetcodeDescription());
     }
   if(sent > 0)
     {
      g_inBasket = true;
      g_openedAt = now;
      LogRow("apertura", lado, entry, spread, move, sent);
     }
   else
     {
      LogRow("orden_rechazada", lado, entry, spread, move);
      g_nextEntry = now + 30;
     }
  }
//+------------------------------------------------------------------+

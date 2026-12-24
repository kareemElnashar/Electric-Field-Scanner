/*
  Electric Field Scanner - Arduino MEGA 2560 (no multiplexer)
  EET433 MEGA Project

  Probe k (C0..C15) is wired DIRECTLY to analog pin A_k.
  Probe positions (cm), matching the printed sheet (3 cm spacing):
    x = 3 * ((k % 4) + 1)
    y = 3 * ((k / 4) + 1)
  (these are positions inside the probe grid; the real position in the box
   is set on the Python side with --first-x / --first-y)

  Electrodes:
    (+) electrode -> D8 through 680 ohm
    (-) electrode -> D9 through 680 ohm
  Common GND between the Mega and everything else.

  If you use an external 5V DC supply instead of D8/D9:
    USE_EXC_PINS = false, REVERSE_POLARITY = false
    (+) electrode to supply (+), (-) electrode to supply (-) AND Mega GND.

  Serial Monitor: 115200 baud.
  Output line:  scan,time_ms,V0,V1,...,V15   (easy to read in MATLAB/Python)
  Lines starting with '#' are comments / the readable 4x4 table.
*/

// ---------------- Settings ----------------
const bool  USE_EXC_PINS     = true;    // drive electrodes from D8/D9
const bool  REVERSE_POLARITY = true;    // alternate polarity and average (avoids electrolysis)
const bool  PRINT_TABLE      = true;    // print readable 4x4 table as comments

const float VREF   = 5.00;              // measure real 5V with a multimeter
const float V_EXC  = 5.00;              // voltage of the D8/D9 pin when HIGH (measure it with the circuit running)

const int   N_PROBES   = 16;
const int   N_SAMPLES  = 20;            // samples averaged per probe
const int   SETTLE_US  = 300;           // wait after selecting analog pin (raise to 1000+ if noisy)
const int   POLARITY_SETTLE_MS = 300;   // wait after changing electrode polarity
const unsigned long SCAN_PERIOD_MS = 2000;

const int PIN_POS = 8;                  // (+) electrode
const int PIN_NEG = 9;                  // (-) electrode

// A0..A15 on the Mega are consecutive: A0 = 54 ... A15 = 69
const int PROBE_PIN[N_PROBES] = {
  A0, A1, A2, A3, A4, A5, A6, A7,
  A8, A9, A10, A11, A12, A13, A14, A15
};

float vFwd[N_PROBES];
float vRev[N_PROBES];
float vOut[N_PROBES];
unsigned long scanNo = 0;

// ---------------- Helpers ----------------
float readProbe(int pin) {
  analogRead(pin);                       // dummy read: let the ADC mux settle
  delayMicroseconds(SETTLE_US);
  long sum = 0;
  for (int i = 0; i < N_SAMPLES; i++) {
    sum += analogRead(pin);
  }
  return (sum / (float)N_SAMPLES) * VREF / 1023.0;
}

void readAll(float *dest) {
  for (int k = 0; k < N_PROBES; k++) {
    dest[k] = readProbe(PROBE_PIN[k]);
  }
}

void excitationForward() {
  if (!USE_EXC_PINS) return;
  digitalWrite(PIN_NEG, LOW);
  digitalWrite(PIN_POS, HIGH);
  delay(POLARITY_SETTLE_MS);
}

void excitationReverse() {
  if (!USE_EXC_PINS) return;
  digitalWrite(PIN_POS, LOW);
  digitalWrite(PIN_NEG, HIGH);
  delay(POLARITY_SETTLE_MS);
}

void excitationOff() {
  if (!USE_EXC_PINS) return;
  digitalWrite(PIN_POS, LOW);
  digitalWrite(PIN_NEG, LOW);
}

// ---------------- Setup / loop ----------------
void setup() {
  Serial.begin(115200);
  pinMode(PIN_POS, OUTPUT);
  pinMode(PIN_NEG, OUTPUT);
  excitationOff();

  Serial.println(F("# Electric Field Scanner - Arduino Mega (direct A0..A15)"));
  Serial.println(F("# Probe k -> A_k ; x = 3*((k%4)+1) cm ; y = 3*((k/4)+1) cm"));
  Serial.print(F("# scan,time_ms"));
  for (int k = 0; k < N_PROBES; k++) {
    Serial.print(F(",V"));
    Serial.print(k);
  }
  Serial.println();
}

void loop() {
  unsigned long t0 = millis();

  // Forward polarity: (+) = D8 HIGH, (-) = D9 LOW
  excitationForward();
  readAll(vFwd);

  if (REVERSE_POLARITY && USE_EXC_PINS) {
    // Reverse polarity, then flip the reading back to the same frame:
    // V_probe(fwd-frame) = V_EXC - V_measured(rev)
    excitationReverse();
    readAll(vRev);
    for (int k = 0; k < N_PROBES; k++) {
      vOut[k] = 0.5f * (vFwd[k] + (V_EXC - vRev[k]));
    }
  } else {
    for (int k = 0; k < N_PROBES; k++) vOut[k] = vFwd[k];
  }

  excitationOff();   // electrodes off between scans (less corrosion)

  scanNo++;

  // CSV line
  Serial.print(scanNo);
  Serial.print(',');
  Serial.print(millis());
  for (int k = 0; k < N_PROBES; k++) {
    Serial.print(',');
    Serial.print(vOut[k], 3);
  }
  Serial.println();

  // Readable table (top row = y = 12 cm, bottom row = y = 3 cm)
  if (PRINT_TABLE) {
    Serial.println(F("# V map (rows: y=12,9,6,3 cm | cols: x=3,6,9,12 cm), (+) electrode on the left"));
    for (int row = 3; row >= 0; row--) {
      Serial.print(F("# "));
      for (int col = 0; col < 4; col++) {
        Serial.print(vOut[row * 4 + col], 3);
        Serial.print(F("   "));
      }
      Serial.println();
    }
  }

  unsigned long dt = millis() - t0;
  if (dt < SCAN_PERIOD_MS) delay(SCAN_PERIOD_MS - dt);
}

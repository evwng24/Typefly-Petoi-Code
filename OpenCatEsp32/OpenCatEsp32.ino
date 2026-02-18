#define BITTLE
#define BiBoard_V1_0

#define VOICE
#define ULTRASONIC
#define PIR
#define DOUBLE_TOUCH
#define DOUBLE_LIGHT
#define DOUBLE_INFRARED_DISTANCE
#define GESTURE
#define ROBOT_ARM
#define WEB_SERVER
#define PERSONALITIES

#include <WiFi.h>
#include <WebServer.h>
#include <esp_wifi.h>
#include <esp_bt.h>
#include "src/OpenCat.h"

// ------------------------ PERSONALITY -------------------------
enum Personality : uint8_t {
  PERS_DEFAULT = 0,
  PERS_HAPPY,
  PERS_SAD,
  PERS_CURIOUS
};

volatile Personality currentPersonality = PERS_DEFAULT;

static inline Personality parsePersonality(const String &s) {
  if (s.equalsIgnoreCase("happy"))   return PERS_HAPPY;
  if (s.equalsIgnoreCase("sad"))      return PERS_SAD;
  if (s.equalsIgnoreCase("curious")) return PERS_CURIOUS;
  return PERS_DEFAULT;
}

static inline const char* personalityName(Personality p) {
  switch (p) {
    case PERS_HAPPY:   return "happy";
    case PERS_SAD:     return "sad";
    case PERS_CURIOUS: return "curious";
    default:           return "default";
  }
}

// ---------------------- SKILL HANDLING ------------------------
void performSkill(const char* baseSkill) {
  const char* skillCmd = baseSkill;

  // Mapping logic
  if (!strcmp(baseSkill, "sit")) skillCmd = "sit";
  else if (!strcmp(baseSkill, "stand")) skillCmd = "up";
  else if (!strcmp(baseSkill, "move_forward")) skillCmd = "wkF";
  else if (!strcmp(baseSkill, "left")) skillCmd = "wkL";
  else if (!strcmp(baseSkill, "right")) skillCmd = "wkR";

#ifdef PERSONALITIES
  if (currentPersonality == PERS_HAPPY) {
    // Add a happy "lifted" motion after the command
    tQueue->addTask(T_SKILL, skillCmd, 800);
    tQueue->addTask(T_SKILL, "lifted", 800);
    return;
  }
#endif

  tQueue->addTask(T_SKILL, skillCmd, 1000);
}

// ------------------------- WEB SERVER --------------------------
#ifdef WEB_SERVER
void handleSit()   {
  performSkill("sit");
  webServer.send(200, "text/plain", "ok sit");
}
void handleStand() {
  performSkill("stand");
  webServer.send(200, "text/plain", "ok stand");
}
void handleMove()  {
  performSkill("move_forward");
  webServer.send(200, "text/plain", "ok fwd");
}
void handleLeft()  {
  performSkill("left");
  webServer.send(200, "text/plain", "ok left");
}
void handleRight() {
  performSkill("right");
  webServer.send(200, "text/plain", "ok right");
}

void handleSetPersonality() {
  if (!webServer.hasArg("value")) return webServer.send(400, "text/plain", "Missing ?value=");
  currentPersonality = parsePersonality(webServer.arg("value"));
  webServer.send(200, "text/plain", "Personality set");
}

void handleGetPersonality() {
  webServer.send(200, "text/plain", personalityName(currentPersonality));
}

void handleWebInterface() {
  String html = "<html><body><h1>Bittle Control</h1>";
  html += "<p><a href='/stand'>Stand</a> | <a href='/sit'>Sit</a></p>";
  html += "<p><a href='/forward'>Forward</a> | <a href='/left'>Left</a> | <a href='/right'>Right</a></p>";
  html += "</body></html>";
  webServer.send(200, "text/html", html);
}
#endif

// ----------------------------------------------------------------------
void setup() {
  Serial.begin(115200);

  // 1. Initialize robot first (this may enable BT)
  initRobot();

  // 2. NOW kill Bluetooth after OpenCat initialization
  btStop();
  esp_bt_controller_deinit();
  esp_bt_mem_release(ESP_BT_MODE_BTDM);

#ifdef WEB_SERVER
  WiFi.begin(ssid, password);

  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }

  // 3. Disable WiFi sleep for responsive HTTP
  esp_wifi_set_ps(WIFI_PS_NONE);

  Serial.println("\nWiFi Connected!");
  Serial.print("IP Address: ");
  Serial.println(WiFi.localIP());

  webServer.on("/", handleWebInterface);
  webServer.on("/sit", handleSit);
  webServer.on("/stand", handleStand);
  webServer.on("/forward", handleMove);
  webServer.on("/left", handleLeft);
  webServer.on("/right", handleRight);
  webServer.on("/setPersonality", handleSetPersonality);
  webServer.on("/getPersonality", handleGetPersonality);

  webServer.begin();
#endif
}
// ----------------------------------------------------------------------
void loop() {
#ifdef WEB_SERVER
  webServer.handleClient(); // High priority
#endif

  // Process movement only if a task is waiting
  if (!tQueue->cleared()) {
    tQueue->popTask();
  } else {
    // Check sensors only when idle to keep CPU free for WiFi
    readEnvironment();
    readSignal();
  }

  dealWithExceptions();

#ifdef NEOPIXEL_PIN
  playLight();
#endif

  reaction();
  yield();
}

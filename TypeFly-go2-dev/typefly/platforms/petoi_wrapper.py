# observation_bittlex.py
from PIL import Image
import threading
import time
import cv2
from overrides import overrides

from ..robot_wrapper import RobotWrapper, RobotObservation
from ..yolo_client import YoloClient
from ..skillset import SkillSet, SkillSetLevel
from ..utils import print_t
from ..robot_info import RobotInfo

import requests
import asyncio
import io


class PetoiObservation(RobotObservation):
    def __init__(self, robot_info: RobotInfo, rate: int = 10):
        super().__init__(robot_info, rate)
        self.rate = rate
        self.yolo_client = YoloClient(robot_info)

        if "camera_url" not in robot_info.extra:
            raise ValueError("Robot info must contain 'camera_url' in extra")

        self.camera_url = robot_info.extra["camera_url"]
        self.cap = None  # unused, but kept for compatibility
        self.latest_result = None
        self.running = False
        self.capture_thread = threading.Thread(target=self._capture_spin)


    def _capture_spin(self):
        print_t(f"[Petoi] Using ESP32-CAM at {self.camera_url}")

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        while self.running:
            try:
                r = requests.get(self.camera_url + "/capture", timeout=10)
                image = Image.open(io.BytesIO(r.content)).convert("RGB")

                # Run YOLO
                result = loop.run_until_complete(
                    self.yolo_client.detect(image)
                )
                self.latest_result = result

            except Exception as e:
                print_t(f"[Petoi ESP32-CAM] capture error: {e}")
                time.sleep(0.2)
                continue

            time.sleep(1 / self.rate)

        print_t("[Petoi] ESP32-CAM capture stopped")


    
    @overrides
    def _start(self):
        self.running = True
        self.capture_thread.start()


    @overrides  
    def _stop(self):
        self.running = False
        if self.capture_thread.is_alive():
            self.capture_thread.join()
        if self.cap is not None:
            self.cap.release()

    @overrides
    async def process_image(self, image: Image.Image):
        await self.yolo_client.detect(image)
    
    @overrides
    def fetch_processed_result(self) -> tuple[Image.Image, list]:
        return self.yolo_client.latest_result

 
class PetoiWrapper(RobotWrapper):
    def __init__(self, robot_info, system_skill_func):
        super().__init__(robot_info, PetoiObservation(robot_info), system_skill_func)

        self.base_url = robot_info.extra.get("ip", "IP_ADDRESS")

        # ==========================
        # LOW-LEVEL SKILLS (Python functions)
        # ==========================
        # Basic movement skills
        self.ll_skillset.add_low_level_skill("stand", lambda: self._send("stand"), "Stand up")
        self.ll_skillset.add_low_level_skill("sit", lambda: self._send("sit"), "Sit down")
        self.ll_skillset.add_low_level_skill("move_forward", lambda: self._send("forward"), "Move forward")
        self.ll_skillset.add_low_level_skill("turn_left", lambda: self._send("left"), "Turn left")
        self.ll_skillset.add_low_level_skill("turn_right", lambda: self._send("right"), "Turn right")
        
        # Complex skills as Python functions (these can be called by the LLM)
        self.ll_skillset.add_low_level_skill("scan", self.scan, "Rotate until object is visible")
        self.ll_skillset.add_low_level_skill("orient", self.orient, "Center object horizontally")
        self.ll_skillset.add_low_level_skill("goto", self.goto, "Move to object until close")
        self.ll_skillset.add_low_level_skill(
                "find_and_sit",
                lambda obj: self.find_and_sit(obj),
                "Find object, move to it, then sit"
        )


        # ==========================
        # HIGH-LEVEL SKILLS (using the DSL)
        # ==========================
        self.hl_skillset = SkillSet(SkillSetLevel.HIGH, self.ll_skillset)

        # Define high-level skills using the string-based DSL
        # These can compose low-level skills
        high_level_skills = [
            {
                "name": "scan_dsl",
                "definition": "8{?is_visible($1){->True}turn_left()}->False",
                "description": "Rotate to find object $1 when it's *not* in current view"
            },
            {
                "name": "orient_dsl",
                "definition": "4{_1=ox($1);?_1>0.55{turn_left()};?_1<0.45{turn_right()};_2=ox($1);?_2<0.55&&_2>0.45{->True}}->False",
                "description": "Rotate to align with object $1",
            },
            {
                "name": "goto_dsl",
                "definition": "?orient_dsl($1){move_forward()}",
                "description": "Move to object $1 in the view (orienting then go forward)"
            },
            # NEW: High-level DSL skill that scans and sits when found
            {
                "name": "scan_and_sit",
                "definition": "?scan_dsl($1){sit()}",
                "description": "Scan for object $1 and sit down when found"
            },
            # NEW: Complete find, approach, and sit workflow
            {
                "name": "find_approach_sit",
                "definition": "?scan_dsl($1){?goto_dsl($1){sit()}}",
                "description": "Find object $1, move close to it, then sit down"
            }
        ]

        for skill in high_level_skills:
            self.hl_skillset.add_high_level_skill(skill['name'], skill['definition'], skill['description'])
    
    @overrides
    def start(self) -> bool:
        self.observation.start()
        return True

    @overrides
    def stop(self):
        self.observation.stop()

    @overrides
    def move(self, dx: float, dy: float) -> tuple[bool, bool]:
        print(f"-> Move by ({dx}, {dy}) cm")
        # Map generic move to Petoi commands
        if dx > 0:
            return self._send("forward")
        elif dx < 0:
            # Note: Petoi might not have backward, adjust as needed
            return self._send("sit")  # or some other command
        return True, False


    @overrides
    def rotate(self, deg: float) -> tuple[bool, bool]:
        print(f"-> Rotate by {deg} degrees")
        # Map generic rotate to Petoi commands
        if deg > 0:
            return self._send("left")
        elif deg < 0:
            return self._send("right")
        return True, False

    # ==========================
    # HTTP SEND
    # ==========================
    def _send(self, cmd):
        try:
            r = requests.get(f"{self.base_url}/{cmd}", timeout=3)
            time.sleep(0.6)
            return r.status_code == 200, False
        except Exception as e:
            print(f"[BittleX] send error: {e}")
            return False, False

    # ==========================
    # LOW-LEVEL SKILLS (Python functions)
    # These can be called directly by the LLM
    # ==========================
    def scan(self, obj_name: str):
        timeout = time.time() + 15
        while time.time() < timeout:
            if self.is_visible(obj_name):
                return True, False
            self._send("left")
        return False, False

    def orient(self, obj_name: str):
        timeout = time.time() + 8
        while time.time() < timeout:
            x = self.ox(obj_name)
            if 0.45 <= x <= 0.55:
                return True, False
            self._send("left" if x > 0.55 else "right")
        return False, False

    def goto(self, obj_name: str):
        timeout = time.time() + 20
        while time.time() < timeout:
            if not self.is_visible(obj_name):
                return False, False

            x = self.ox(obj_name)
            y = self.oy(obj_name)

            if x > 0.55:
                self._send("left")
                continue
            elif x < 0.45:
                self._send("right")
                continue

            if y >= 0.70:
                return True, False

            self._send("forward")

        return False, False

    def find_and_sit(self, obj_name: str):
        """Python implementation: scan, orient, goto, then sit"""
        if not self.scan(obj_name)[0]:
            return False, False
        if not self.orient(obj_name)[0]:
            return False, False
        if not self.goto(obj_name)[0]:
            return False, False

        self._send("sit")
        return True, False
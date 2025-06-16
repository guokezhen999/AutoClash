from Utils.WindowTools import captureScreenRegion
from Detections.DetectionTarget import findTargetSingle
from Utils.AutoOperations import moveAndClick, getPosMoved, sleepForRandomTime
from Detections.DetectionOCR import findAllTextInRelativeRegion

from pathlib import Path
import numpy as np


class BasicEnv:
    def __init__(self, screenRegion):
        self.screenRegion = screenRegion
        self.screenX, self.screenY, self.screenWidth, self.screenHeight = screenRegion

        currentPath = Path(__file__)
        self.currentDir = currentPath.parent
        self.cacheDir = (self.currentDir / ".." / "cache").resolve()
        self.resDir = (self.currentDir / ".." / "res").resolve()

        self.buttonDir = (self.cacheDir / ".." / "res/buttons").resolve()
        self.labelDir = (self.currentDir / ".." / "res/labels").resolve()
        self.screenShotPath = (self.cacheDir / "screenShot.png").resolve()

        self.imgEndAttackPath = (self.buttonDir / "end_attack.png").resolve()
        self.imgQuitGameButtonPath = (self.buttonDir / "quit_game.png").resolve()
        self.imgClearButtonPath = (self.buttonDir / "clear.png").resolve()
        self.imgCOCPath = (self.buttonDir / "clash_of_clans.png").resolve()

        self.toolBarRegion = (0.47, 0.0, 1.0, 0.799)

    def isEndAttackButtonExists(self):
        bestMatchDict = findTargetSingle(str(self.screenShotPath), str(self.imgEndAttackPath), threshold=0.9,
                                         scales=np.linspace(0.5, 1.5, 21))
        if bestMatchDict is not None:
            return True
        return False

    def getEndAttackButtonLoc(self):
        bestMatchDict = findTargetSingle(str(self.screenShotPath), str(self.imgEndAttackPath), threshold=0.9,
                                         scales=np.linspace(0.5, 1.5, 21))
        if bestMatchDict is not None:
            return bestMatchDict.get("center")

    def captureScreen(self):
        captureScreenRegion(self.screenRegion, self.screenShotPath)

    def terminateAndEnterGame(self):
        # 切换任务
        self.captureScreen()
        match = findTargetSingle(str(self.screenShotPath), str(self.imgQuitGameButtonPath), self.toolBarRegion)
        if match is not None:
            print(match)
            pos = match.get('center')
            pos = getPosMoved(self.screenRegion, *pos)
            moveAndClick(*pos)
        else:
            return False
        # 清除
        sleepForRandomTime(2.0, 2.1)
        self.captureScreen()
        match = findTargetSingle(str(self.screenShotPath), str(self.imgClearButtonPath))
        if match is not None:
            print(match)
            pos = match.get('center')
            pos = getPosMoved(self.screenRegion, *pos)
            moveAndClick(*pos)
        else:
            return False
        # 重新进入
        sleepForRandomTime(0.3, 0.4)
        self.captureScreen()
        match = findTargetSingle(str(self.screenShotPath), str(self.imgCOCPath))
        if match is not None:
            print(match)
            pos = match.get('center')
            pos = getPosMoved(self.screenRegion, *pos)
            moveAndClick(*pos)
            sleepForRandomTime(2.0, 2.1)
            return True
        else:
            return False

if __name__ == '__main__':
    from Utils.WindowTools import activateApp, getWindowInfo

    app = 'MuMu安卓设备'
    window = getWindowInfo(app)[0]
    bounds: dict = window.get('bounds')
    windowRegion = (bounds.get('X'), bounds.get('Y'), bounds.get('Width'), bounds.get('Height'))
    activateApp(app)

    env = BasicEnv(windowRegion)
    env.terminateAndEnterGame()



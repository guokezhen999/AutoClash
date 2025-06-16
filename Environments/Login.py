from Detections.DetectionOCR import checkTextInRelativeRegion
from Environments.BasicEnv import BasicEnv
from Detections.DetectionTarget import findTargetSingle
import numpy as np
from Utils.AutoOperations import moveAndClick, getPosMoved

class Login(BasicEnv):
    def __init__(self, screenRegion):
        super().__init__(screenRegion)
        self.comeBackBounds = (0.407, 0.183, 0.588, 0.232)  # 左上角和右下角的坐标
        self.confirmPicPath = (self.buttonDir / "come_back_confirm.png").resolve()

    def isComeBackPage(self) -> bool:
        res, _ = checkTextInRelativeRegion(self.screenShotPath, self.comeBackBounds, "欢迎回来")
        return res

    def isCapitalAttackRewardPage(self):
        template_path = (self.buttonDir / "capital_attack_rewards.png").resolve()
        match = findTargetSingle(self.screenShotPath, template_path)
        if match is not None:
            return True
        return False

    def closeCapitalAttackRewardPage(self):
        template_path = (self.buttonDir / "magic_items_X.png").resolve()
        match = findTargetSingle(self.screenShotPath, template_path)
        if match is not None:
            pos = match.get('center')
            pos = getPosMoved(self.screenRegion, *pos)
            moveAndClick(*pos)
            return True
        return False

    def findConfirmButton(self):
        bestMatchDict = findTargetSingle(self.screenShotPath, self.confirmPicPath, threshold=0.9,
                                         scales=np.linspace(0.5, 1.5, 21))
        if bestMatchDict is not None:
            return bestMatchDict.get('center')

    def enter(self):
        self.captureScreen()
        print(self.screenRegion)
        if self.isComeBackPage():
            loc = self.findConfirmButton()
            print(loc)
            if loc is not None:
                locMoved = getPosMoved(self.screenRegion, loc[0], loc[1])
                moveAndClick(*locMoved)

    def isReloginPage(self):
        res1, _ = checkTextInRelativeRegion(self.screenShotPath, relativeRegionCoords=(0.24, 0.42, 0.75, 0.66),
                                  targetText='连接')
        res2, _ = checkTextInRelativeRegion(self.screenShotPath, relativeRegionCoords=(0.24, 0.42, 0.75, 0.66),
                                            targetText='错误')
        return res1 or res2

def test():
    from Utils.WindowTools import activateApp, getWindowInfo
    app = 'MuMu安卓设备'
    window = getWindowInfo(app)[0]
    bounds: dict = window.get('bounds')
    windowRegion = (bounds.get('X'), bounds.get('Y'), bounds.get('Width'), bounds.get('Height'))
    activateApp(app)

    login = Login(windowRegion)
    login.enter()


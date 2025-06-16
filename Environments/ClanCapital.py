from Environments.BasicEnv import BasicEnv
from Environments.ClanCapitalAttack import ClanCapitalAttack
from Detections.DetectionOCR import checkTextInRelativeRegion, findAllTextInRelativeRegion
from Detections.DetectionTarget import findTargetSingle, findTemplateMulti

from Utils.AutoOperations import getPosMoved, moveAndClick, dragFromDownToUp, dragFromUpToDown, sleepForRandomTime

class ClanCapital(BasicEnv):
    def __init__(self, screenResion):
        super().__init__(screenResion)

        self.attackConfirmBounds = (0.420, 0.093, 0.578, 0.148)
        self.chancesBounds = (0.8975, 0.7663, 0.9737, 0.8115)

        self.imgCapitalAttackMapEntryPath = (self.buttonDir / "capital_attack_map_entry.png").resolve()
        self.imgNextAttackPath = (self.buttonDir / "capital_next_attack.png").resolve()
        self.imgAttackButtonPath = (self.buttonDir / "capital_attack_button.png").resolve()
        self.imgAttackConfirmButtonPath = (self.buttonDir / "capital_attack_confirm_button.png").resolve()

        self.capitalsDir = (self.buttonDir / ".." / "capital/capitals").resolve()

        self.attack = True
        self.donate = True

    def isAttackConfirmPage(self) -> bool:
        res, _ = checkTextInRelativeRegion(self.screenShotPath, self.attackConfirmBounds, "要")
        return res

    def getChancesLeft(self):
        for i in range(6):
            path = (self.labelDir / f"{i}.png").resolve()
            res = findTargetSingle(self.screenShotPath, path, self.chancesBounds, threshold=0.97)
            if res is not None:
                print("剩余次数=", i)
                return i
        return None

    def findCapitalToAttack(self):
        dragFromDownToUp(self.screenRegion, strength=0.1)
        res = []
        for i in range(3, 6):
            self.captureScreen()
            capitalPath = f'{self.capitalsDir}/capital_sub_{i}.png'
            resTmp = findTemplateMulti(self.screenShotPath, capitalPath)
            if len(resTmp) > 0:
                for e in resTmp:
                    res.append(e.get('center'))
                for t in res:
                    print(t)
                res = sorted(res, key=lambda loc : loc[1])
                pos = res[-1]
                pos = getPosMoved(self.screenRegion, *pos)
                moveAndClick(*pos, moveDurationBase=0.1)
                return True
        # 寻找主城
        dragFromUpToDown(self.screenRegion, strength=0.2)
        sleepForRandomTime()
        for i in range(3, 6):
            self.captureScreen()
            capitalPath = f'{self.capitalsDir}/capital_sub_{i}.png'
            resTmp = findTemplateMulti(self.screenShotPath, capitalPath)
            if len(resTmp) > 0:
                for e in resTmp:
                    res.append(e.get('center'))
                for t in res:
                    print(t)
                res = sorted(res, key=lambda loc : loc[1])
                pos = res[-1]
                pos = getPosMoved(self.screenRegion, *pos)
                moveAndClick(*pos, moveDurationBase=0.1)
                return True
        sleepForRandomTime(0.8, 1.0)
        self.captureScreen()
        for i in range(10, 11):
            capitalPath = f'{self.capitalsDir}/capital_main_{i}.png'
            res = findTargetSingle(self.screenShotPath, capitalPath)
            if res is not None:
                pos = res['center']
                pos = getPosMoved(self.screenRegion, *pos)
                moveAndClick(*pos, moveDurationBase=0.1)
                return True
        return False

    def enterAttack(self):
        sleepForRandomTime(1.0, 1.1)
        # 寻找突袭入口
        flag = True
        count = 0
        while flag:
            self.captureScreen()
            match1 = findTargetSingle(self.screenShotPath, self.imgNextAttackPath)
            if match1 is not None:
                pos = match1.get('center')
                pos = getPosMoved(self.screenRegion, *pos)
                moveAndClick(*pos, moveDurationBase=0.1)
                flag = False
            else:
                match2 = findTargetSingle(self.screenShotPath, self.imgCapitalAttackMapEntryPath)
                if match2 is not None:
                    pos = match2.get('center')
                    pos = getPosMoved(self.screenRegion, *pos)
                    moveAndClick(*pos, moveDurationBase=0.1)
                    flag = False
            count += 1
            if count >= 5:
                break
            sleepForRandomTime(1.5, 2.0)

        # 判断剩余进攻次数
        sleepForRandomTime()
        self.captureScreen()
        chances = self.getChancesLeft()
        if chances == 0:
            # 回村庄
            pos = getPosMoved(self.screenRegion, 65, 433, False)
            moveAndClick(*pos, moveDurationBase=0.1)
            sleepForRandomTime()
            pos = getPosMoved(self.screenRegion, 41, 455, False)
            moveAndClick(*pos)
            return False
        # 寻找要打的都城
        if self.findCapitalToAttack() == False:
            return False
        else:
            self.captureScreen()
            attackButtonMatch = findTargetSingle(self.screenShotPath, self.imgAttackButtonPath)
            if attackButtonMatch is not None:
                pos = attackButtonMatch.get('center')
                pos = getPosMoved(self.screenRegion, *pos)
                moveAndClick(*pos, moveDurationBase=0.1)
            else:
                return False
        self.captureScreen()
        attackConfirmButtonMatch = findTargetSingle(self.screenShotPath, self.imgAttackConfirmButtonPath)
        if attackConfirmButtonMatch is not None:
            pos = attackConfirmButtonMatch.get('center')
            pos = getPosMoved(self.screenRegion, *pos)
            moveAndClick(*pos, moveDurationBase=0.1)
        else:
            return False

        sleepForRandomTime()
        templatePath = (self.buttonDir / 'capital_attack_button_full.png').resolve()
        self.captureScreen()
        capitalGoldFullMatch = findTargetSingle(self.screenShotPath, templatePath)
        if capitalGoldFullMatch is not None:
            pos = capitalGoldFullMatch.get('center')
            pos = getPosMoved(self.screenRegion, *pos)
            moveAndClick(*pos, moveDurationBase=0.1)

        # 进入进攻页面
        capitalAttack = ClanCapitalAttack(self.screenRegion)
        return capitalAttack.start()

    def start(self):
        return self.enterAttack()

if __name__ == '__main__':
    from Utils.WindowTools import activateApp, getWindowInfo
    app = 'MuMu安卓设备'
    window = getWindowInfo(app)[0]
    bounds: dict = window.get('bounds')
    windowRegion = (bounds.get('X'), bounds.get('Y'), bounds.get('Width'), bounds.get('Height'))
    activateApp(app)

    capital = ClanCapital(windowRegion)
    # capital.captureScreen()
    # capital.getChancesLeft()
    capital.captureScreen()
    capital.enterAttack()
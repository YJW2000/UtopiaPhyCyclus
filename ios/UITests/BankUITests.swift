import XCTest

final class BankUITests: XCTestCase {
    func testUpdatePromptCanBeDeferredUntilNextLaunch() throws {
        continueAfterFailure = false
        XCUIDevice.shared.orientation = .landscapeLeft
        let app = XCUIApplication()
        let releases: [[String: Any]] = ["math", "physics", "chemistry"].map { subject in
            let tag = "\(subject)-v99.0.0"
            let name = "Utopia-\(subject)-99.0.0-ipad.zip"
            return ["tag_name": tag, "draft": false, "prerelease": false, "body": "测试更新",
                    "published_at": "2026-12-04T00:00:00Z",
                    "assets": [["name": name, "state": "uploaded",
                                "browser_download_url": "https://github.com/YJW2000/UtopiaPhyCyclus/releases/download/\(tag)/\(name)"]]]
        }
        app.launchEnvironment["UTOPIA_UI_TEST_RELEASES"] = String(decoding: try JSONSerialization.data(withJSONObject: releases), as: UTF8.self)
        app.launch()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 15))
        XCTAssertTrue(app.buttons["backupAndUpdate"].waitForExistence(timeout: 15))
        app.buttons["closeUpdateSettings"].tap()
        XCTAssertTrue(app.buttons["addQuestion"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["closeUpdateSettings"].exists)
        app.terminate()
        XCTAssertTrue(app.wait(for: .notRunning, timeout: 15))
        app.launch()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 15))
        XCTAssertTrue(app.buttons["closeUpdateSettings"].waitForExistence(timeout: 15))
        XCTAssertTrue(app.buttons["backupAndUpdate"].exists)
    }

    func testCreateSearchAndReopenLocalQuestion() throws {
        continueAfterFailure = false
        XCUIDevice.shared.orientation = .landscapeLeft
        let app = XCUIApplication()
        app.launchEnvironment["UTOPIA_UI_TEST_RELEASES"] = "[]"
        let prompt = "Offline " + UUID().uuidString.prefix(8)
        app.launch()
        let add = app.buttons["addQuestion"]
        XCTAssertTrue(add.waitForExistence(timeout: 15))
        add.tap()
        for (field, value) in [("questionYear", "2026"), ("questionPaper", "LocalPaper"), ("questionNumber", "5")] {
            let input = app.textFields[field]
            XCTAssertTrue(input.waitForExistence(timeout: 10))
            input.tap()
            input.typeText(value)
        }
        let input = app.textViews["questionPrompt"]
        XCTAssertTrue(input.waitForExistence(timeout: 10))
        input.tap()
        input.typeText(String(prompt))
        app.buttons["saveQuestion"].tap()
        let confirmation = app.alerts["确认录入题目"]
        XCTAssertTrue(confirmation.waitForExistence(timeout: 5))
        let confirm = confirmation.buttons.matching(identifier: "confirmSaveQuestion").firstMatch
        XCTAssertTrue(confirm.exists)
        confirm.tap()
        XCTAssertTrue(app.staticTexts["questionDetailPrompt"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["questionDetailSource"].label.contains("2026 · M · LocalPaper · 5"))
        app.buttons["togglePaperSelection"].tap()
        app.buttons["openPaper"].tap()
        XCTAssertTrue(app.buttons["exportPaper"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["exportPaper"].isEnabled)
        app.terminate()
        app.launch()
        let search = app.textFields["searchQuestions"]
        XCTAssertTrue(search.waitForExistence(timeout: 15))
        search.tap()
        search.typeText(String(prompt))
        let row = app.descendants(matching: .any).matching(identifier: "questionRow").matching(
            NSPredicate(format: "label == %@", String(prompt))
        ).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        row.tap()
        XCTAssertEqual(app.staticTexts["questionDetailPrompt"].label, String(prompt))
    }
}

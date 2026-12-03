import XCTest

final class BankUITests: XCTestCase {
    func testCreateSearchAndReopenLocalQuestion() throws {
        continueAfterFailure = false
        XCUIDevice.shared.orientation = .landscapeLeft
        let app = XCUIApplication()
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

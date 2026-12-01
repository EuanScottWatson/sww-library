import XCTest

final class LibraryUITests: XCTestCase {
    func testCatalogueAndAuthorNavigation() {
        let app = XCUIApplication()
        app.launchArguments += ["-serverURL", "http://127.0.0.1:18782"]
        app.launch()
        app.tabBars.buttons["Library"].tap()
        let book = app.staticTexts["Simulator Sample Book"]
        XCTAssertTrue(book.waitForExistence(timeout: 20))
        book.tap()
        XCTAssertTrue(app.webViews.staticTexts["Simulator Sample Book"].waitForExistence(timeout: 20))
        app.tabBars.buttons["Authors"].tap()
        XCTAssertTrue(app.staticTexts["Simulator Sample Author"].waitForExistence(timeout: 20))
    }
}

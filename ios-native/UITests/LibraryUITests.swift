import XCTest

final class LibraryUITests: XCTestCase {
    func testAuthenticatedLibraryWorkflows() {
        let app = XCUIApplication()
        app.launchArguments += ["-serverURL", "http://127.0.0.1:18782"]
        app.launch()

        let web = app.webViews.firstMatch
        let username = web.textFields["Username"]
        XCTAssertTrue(username.waitForExistence(timeout: 30))
        username.tap()
        username.typeText("simulator")
        let password = web.secureTextFields["Password"]
        password.tap()
        password.typeText("simulator-password")
        web.buttons["Sign in"].tap()
        XCTAssertTrue(web.staticTexts["Simulator Sample Book"].waitForExistence(timeout: 30))

        app.tabBars.buttons["Library"].tap()
        let book = app.staticTexts["Simulator Sample Book"]
        XCTAssertTrue(book.waitForExistence(timeout: 30))
        book.tap()
        XCTAssertTrue(web.staticTexts["BOOK DETAILS"].waitForExistence(timeout: 30))
        let edit = web.links["Edit"].firstMatch
        scrollTo(edit, in: web)
        edit.tap()
        let finish = web.buttons["I'm finished"]
        scrollTo(finish, in: web)
        finish.tap()
        XCTAssertTrue(web.staticTexts["Book marked as read."].waitForExistence(timeout: 30))

        app.tabBars.buttons["Authors"].tap()
        let author = app.staticTexts["Simulator Sample Author"]
        XCTAssertTrue(author.waitForExistence(timeout: 30))
        author.tap()
        XCTAssertTrue(web.staticTexts["Simulator Sample Author"].firstMatch.waitForExistence(timeout: 30))

        app.tabBars.buttons["Statistics"].tap()
        XCTAssertTrue(web.staticTexts["READING STATISTICS"].waitForExistence(timeout: 30))
        XCTAssertTrue(web.staticTexts["180 pages"].waitForExistence(timeout: 30))

        app.tabBars.buttons["Add book"].tap()
        let isbn = web.textFields["Paperback ISBN"].firstMatch
        XCTAssertTrue(isbn.waitForExistence(timeout: 30))
        isbn.tap()
        isbn.typeText("9780140328721")
        web.buttons["Fill book details"].tap()
        let loaded = web.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "Book details loaded")).firstMatch
        XCTAssertTrue(loaded.waitForExistence(timeout: 30))
        let add = web.buttons["Add book"]
        scrollTo(add, in: web)
        add.tap()
        XCTAssertTrue(web.staticTexts["Book added."].waitForExistence(timeout: 30))

        app.tabBars.buttons["Library"].tap()
        let backToLibrary = app.navigationBars.buttons["Library"]
        XCTAssertTrue(backToLibrary.waitForExistence(timeout: 10))
        backToLibrary.tap()
        XCTAssertTrue(app.staticTexts["Simulator ISBN Book"].waitForExistence(timeout: 30))
    }

    private func scrollTo(_ element: XCUIElement, in web: XCUIElement) {
        for _ in 0..<12 where !element.isHittable { web.swipeUp() }
        XCTAssertTrue(element.waitForExistence(timeout: 10))
    }
}

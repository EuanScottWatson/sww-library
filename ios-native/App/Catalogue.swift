import SwiftUI
import WebKit

struct Book: Decodable, Identifiable {
    let id: Int
    let title: String
    let authors: String
    let cover: String
    let isbn: String
    let asin: String
}
struct Reader: Decodable, Identifiable { let id: Int; let name: String }
struct Catalogue: Decodable { let profile: Int?; let profiles: [Reader]; let books: [Book] }
struct Author: Decodable, Identifiable { let id: Int; let name: String; let book_count: Int }
struct Authors: Decodable { let authors: [Author] }

enum LibraryError: LocalizedError {
    case authentication, server, invalidAddress
    var errorDescription: String? {
        switch self {
        case .authentication: return "Sign in on the Home tab to view your library."
        case .server: return "The library server could not complete the request."
        case .invalidAddress: return "The server address is invalid."
        }
    }
}

@MainActor
func fetchLibrary<T: Decodable>(_ path: String, server: String) async throws -> T {
    guard let url = URL(string: server + path) else { throw LibraryError.invalidAddress }
    let cookies = await WKWebsiteDataStore.default().httpCookieStore.allCookies()
    for cookie in cookies { HTTPCookieStorage.shared.setCookie(cookie) }
    let (data, response) = try await URLSession.shared.data(from: url)
    guard let response = response as? HTTPURLResponse else { throw LibraryError.server }
    if response.statusCode == 401 { throw LibraryError.authentication }
    guard (200..<300).contains(response.statusCode) else { throw LibraryError.server }
    return try JSONDecoder().decode(T.self, from: data)
}

struct CatalogueScreen: View {
    let server: String
    let active: Bool
    let showHome: () -> Void
    @State private var catalogue: Catalogue?
    @State private var profile: Int?
    @State private var query = ""
    @State private var error: String?
    @State private var loading = false
    @State private var requestID = UUID()

    var body: some View {
        Group {
            if let catalogue {
                List {
                    if let error { Text(error).foregroundStyle(.red) }
                    if catalogue.profiles.count > 1 {
                        Picker("Reader", selection: $profile) {
                            ForEach(catalogue.profiles) { reader in Text(reader.name).tag(Optional(reader.id)) }
                        }
                    }
                    NavigationLink {
                        WebsiteScreen(title: "Library filters", path: "/library/?user=\(profile ?? 0)", server: server)
                    } label: { Label("Filters and sorting", systemImage: "line.3.horizontal.decrease.circle") }
                    ForEach(catalogue.books.filter { query.isEmpty || "\($0.title) \($0.authors) \($0.isbn) \($0.asin)".localizedCaseInsensitiveContains(query) }) { book in
                        NavigationLink {
                            WebsiteScreen(title: book.title, path: "/books/\(book.id)/?user=\(profile ?? 0)", server: server)
                        } label: {
                            HStack(spacing: 12) {
                                AsyncImage(url: URL(string: book.cover, relativeTo: URL(string: server))) { image in
                                    image.resizable().scaledToFit()
                                } placeholder: { Color.secondary.opacity(0.12) }
                                .frame(width: 42, height: 62).clipped().accessibilityHidden(true)
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(book.title).font(.headline)
                                    if !book.authors.isEmpty { Text(book.authors).font(.subheadline).foregroundStyle(.secondary) }
                                }
                            }.padding(.vertical, 3)
                        }
                    }
                }
                .searchable(text: $query, prompt: "Title, author or ISBN")
                .refreshable { await load() }
                .overlay { if catalogue.books.isEmpty { Text("No books for this reader yet.").foregroundStyle(.secondary) } }
            } else if loading { ProgressView("Loading library…") }
            else { ErrorView(message: error, showHome: showHome, retry: { Task { await load() } }) }
        }
        .navigationTitle("Library")
        .task(id: server) { catalogue = nil; profile = nil; await load() }
        .onChange(of: profile) { _ in catalogue = nil; Task { await load() } }
        .onChange(of: active) { if $0 { Task { await load() } } }
    }

    private func load() async {
        let currentRequest = UUID()
        requestID = currentRequest
        loading = true
        defer { if requestID == currentRequest { loading = false } }
        let requestedProfile = profile
        do {
            let suffix = requestedProfile.map { "?user=\($0)" } ?? ""
            let result: Catalogue = try await fetchLibrary("/api/mobile/catalogue/" + suffix, server: server)
            guard requestID == currentRequest, profile == requestedProfile else { return }
            catalogue = result
            if profile == nil { profile = result.profile }
            error = nil
        } catch {
            if requestID == currentRequest, profile == requestedProfile {
                if let libraryError = error as? LibraryError, case .authentication = libraryError { catalogue = nil }
                self.error = error.localizedDescription
            }
        }
    }
}

struct AuthorsScreen: View {
    let server: String
    let active: Bool
    let showHome: () -> Void
    @State private var authors: [Author]?
    @State private var query = ""
    @State private var error: String?
    @State private var loading = false
    @State private var requestID = UUID()

    var body: some View {
        Group {
            if let authors {
                List {
                    NavigationLink {
                        WebsiteScreen(title: "Author filters", path: "/authors/", server: server)
                    } label: { Label("Filters and sorting", systemImage: "line.3.horizontal.decrease.circle") }
                    ForEach(authors.filter { query.isEmpty || $0.name.localizedCaseInsensitiveContains(query) }) { author in
                        NavigationLink {
                            WebsiteScreen(title: author.name, path: "/authors/\(author.id)/", server: server)
                        } label: {
                            VStack(alignment: .leading) {
                                Text(author.name).font(.headline)
                                Text("\(author.book_count) \(author.book_count == 1 ? "book" : "books") in catalogue")
                                    .font(.subheadline).foregroundStyle(.secondary)
                            }.padding(.vertical, 3)
                        }
                    }
                }.searchable(text: $query, prompt: "Author name").refreshable { await load() }
            } else if loading { ProgressView("Loading authors…") }
            else { ErrorView(message: error, showHome: showHome, retry: { Task { await load() } }) }
        }
        .navigationTitle("Authors")
        .task(id: server) { authors = nil; await load() }
        .onChange(of: active) { if $0 { Task { await load() } } }
    }

    private func load() async {
        let currentRequest = UUID()
        requestID = currentRequest
        loading = true
        defer { if requestID == currentRequest { loading = false } }
        do {
            let result: Authors = try await fetchLibrary("/api/mobile/authors/", server: server)
            guard requestID == currentRequest else { return }
            authors = result.authors
            error = nil
        } catch {
            guard requestID == currentRequest else { return }
            if let libraryError = error as? LibraryError, case .authentication = libraryError { authors = nil }
            self.error = error.localizedDescription
        }
    }
}

struct ErrorView: View {
    let message: String?
    let showHome: () -> Void
    let retry: () -> Void
    var body: some View {
        VStack(spacing: 14) {
            Image(systemName: "books.vertical").font(.largeTitle).foregroundStyle(.secondary)
            Text(message ?? "Unable to load the library.").multilineTextAlignment(.center)
            Button("Try again", action: retry).buttonStyle(.borderedProminent)
            Button("Go to Home", action: showHome)
        }.padding()
    }
}

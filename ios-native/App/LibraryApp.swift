import SwiftUI
import WebKit

@main
struct LibraryApp: App {
    var body: some Scene {
        WindowGroup { LibraryRoot() }
    }
}

struct LibraryRoot: View {
    @AppStorage("serverURL") private var serverURL = "http://192.168.32.48:3002"
    @State private var tab = 0
    @State private var settingsPresented = false

    var body: some View {
        TabView(selection: $tab) {
            NavigationStack {
                WebsiteScreen(title: "Home", path: "/", server: serverURL, active: tab == 0)
                    .toolbar { settingsButton }
            }
            .tabItem { Label("Home", systemImage: "house") }.tag(0)

            NavigationStack {
                CatalogueScreen(server: serverURL, active: tab == 1, showHome: { tab = 0 })
                    .toolbar { settingsButton }
            }
            .tabItem { Label("Library", systemImage: "books.vertical") }.tag(1)

            NavigationStack {
                AuthorsScreen(server: serverURL, active: tab == 2, showHome: { tab = 0 })
                    .toolbar { settingsButton }
            }
            .tabItem { Label("Authors", systemImage: "person.2") }.tag(2)

            NavigationStack {
                WebsiteScreen(title: "Statistics", path: "/stats/", server: serverURL, active: tab == 3)
                    .toolbar { settingsButton }
            }
            .tabItem { Label("Statistics", systemImage: "chart.bar") }.tag(3)

            NavigationStack {
                WebsiteScreen(title: "Add book", path: "/books/new/", server: serverURL, active: tab == 4)
                    .toolbar { settingsButton }
            }
            .tabItem { Label("Add book", systemImage: "plus.book.closed") }.tag(4)
        }
        .tint(Color(red: 0.55, green: 0.35, blue: 0.22))
        .sheet(isPresented: $settingsPresented) { ServerSettings(serverURL: $serverURL) }
    }

    private var settingsButton: some ToolbarContent {
        ToolbarItem(placement: .navigationBarTrailing) {
            Button { settingsPresented = true } label: { Image(systemName: "gearshape") }
                .accessibilityLabel("Server settings")
        }
    }
}

struct ServerSettings: View {
    @Binding var serverURL: String
    @Environment(\.dismiss) private var dismiss
    @State private var draft = ""
    @State private var invalid = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Server address", text: $draft)
                        .textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
                    if invalid { Text("Enter an HTTP or HTTPS address.").foregroundStyle(.red) }
                } header: {
                    Text("Library server")
                } footer: {
                    Text("Use the home server address on Wi-Fi, or a private HTTPS or Tailscale address when away.")
                }
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        let value = draft.trimmingCharacters(in: .whitespacesAndNewlines)
                        guard let url = URL(string: value), ["http", "https"].contains(url.scheme?.lowercased() ?? ""),
                              url.host != nil, url.user == nil, url.password == nil,
                              (url.path.isEmpty || url.path == "/"), url.query == nil, url.fragment == nil else {
                            invalid = true; return
                        }
                        serverURL = value.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
                        dismiss()
                    }
                }
            }
            .onAppear { draft = serverURL }
        }
    }
}

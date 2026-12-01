import SwiftUI
import WebKit

@MainActor
final class BrowserModel: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate {
    let webView: WKWebView
    @Published var canGoBack = false
    @Published var loading = false
    @Published var error: String?
    private var baseHost: String?

    override init() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        webView = WKWebView(frame: .zero, configuration: configuration)
        super.init()
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = true
    }

    func open(server: String, path: String) {
        guard let url = URL(string: server + path) else { error = "Invalid server address."; return }
        baseHost = url.host
        error = nil
        webView.load(URLRequest(url: url))
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        loading = true
        error = nil
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        loading = false
        canGoBack = webView.canGoBack
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError failure: Error) {
        loading = false
        let nsError = failure as NSError
        if nsError.code != NSURLErrorCancelled { error = failure.localizedDescription }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError failure: Error) {
        loading = false
        if (failure as NSError).code != NSURLErrorCancelled { error = failure.localizedDescription }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        if url.host != baseHost, action.navigationType == .linkActivated {
            UIApplication.shared.open(url)
            decisionHandler(.cancel)
        } else {
            decisionHandler(.allow)
        }
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if action.targetFrame == nil, let url = action.request.url {
            if url.host == baseHost { webView.load(action.request) } else { UIApplication.shared.open(url) }
        }
        return nil
    }
}

struct WebView: UIViewRepresentable {
    let webView: WKWebView
    func makeUIView(context: Context) -> WKWebView { webView }
    func updateUIView(_ view: WKWebView, context: Context) { }
}

struct WebsiteScreen: View {
    let title: String
    let path: String
    let server: String
    var active = true
    @StateObject private var browser = BrowserModel()

    var body: some View {
        ZStack {
            WebView(webView: browser.webView)
            if let error = browser.error {
                VStack(spacing: 12) {
                    Image(systemName: "wifi.exclamationmark").font(.largeTitle)
                    Text("Can't reach the library").font(.headline)
                    Text(error).font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center)
                    Button("Try again") { browser.open(server: server, path: path) }.buttonStyle(.borderedProminent)
                }.padding().background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12)).padding()
            }
        }
        .navigationTitle(title).navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .navigationBarLeading) {
                HStack {
                    Button { browser.webView.goBack() } label: { Image(systemName: "chevron.backward") }
                        .disabled(!browser.canGoBack).accessibilityLabel("Go back")
                    Button { browser.webView.reload() } label: { Image(systemName: "arrow.clockwise") }
                        .accessibilityLabel("Reload")
                }
            }
        }
        .overlay(alignment: .top) { if browser.loading { ProgressView().controlSize(.small) } }
        .task(id: server + path) { browser.open(server: server, path: path) }
        .onChange(of: active) { isActive in
            guard isActive, let currentPath = browser.webView.url?.path else { return }
            let dashboardNeedsRefresh = path == "/" && currentPath == "/"
            let statisticsNeedRefresh = path == "/stats/" && currentPath == "/stats/"
            if currentPath == "/accounts/login/" || dashboardNeedsRefresh || statisticsNeedRefresh {
                browser.webView.reload()
            }
        }
    }
}

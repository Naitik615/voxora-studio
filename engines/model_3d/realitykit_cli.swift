import Foundation
import ModelIO
import RealityKit

@main
struct RealityKitCLI {
    static func runPass(
        inputURL: URL,
        usdzURL: URL,
        outputOBJ: URL,
        detail: PhotogrammetrySession.Request.Detail,
        masking: Bool,
        sequential: Bool
    ) async -> (ok: Bool, error: String) {
        do {
            try? FileManager.default.removeItem(at: usdzURL)
            var config = PhotogrammetrySession.Configuration()
            config.featureSensitivity = .high
            config.sampleOrdering = sequential ? .sequential : .unordered
            config.isObjectMaskingEnabled = masking

            let session = try PhotogrammetrySession(input: inputURL, configuration: config)
            try session.process(requests: [.modelFile(url: usdzURL, detail: detail)])

            var skipped = 0
            for try await output in session.outputs {
                switch output {
                case .requestComplete(_, let result):
                    if case .modelFile(let url) = result {
                        let asset = MDLAsset(url: url)
                        try asset.export(to: outputOBJ)
                        print("REALITYKIT_OK \(outputOBJ.path) skipped=\(skipped) masking=\(masking) seq=\(sequential)")
                        return (true, "")
                    }
                case .requestError(_, let error):
                    return (false, "Photogrammetry failed: \(error.localizedDescription) (skipped=\(skipped))")
                case .processingCancelled:
                    return (false, "Photogrammetry cancelled.")
                case .invalidSample(let id, let reason):
                    skipped += 1
                    fputs("Skipped sample \(id): \(reason)\n", stderr)
                default:
                    break
                }
            }
            return (false, "Photogrammetry finished without model.")
        } catch {
            return (false, "RealityKit error: \(error.localizedDescription)")
        }
    }

    static func main() async {
        let args = CommandLine.arguments
        guard args.count >= 3 else {
            fputs("Usage: realitykit_cli <input_dir> <output_obj_path> [reduced|medium|full]\n", stderr)
            exit(2)
        }
        let inputURL = URL(fileURLWithPath: args[1], isDirectory: true)
        let outputOBJ = URL(fileURLWithPath: args[2])
        let detailArg = args.count >= 4 ? args[3].lowercased() : "medium"

        guard PhotogrammetrySession.isSupported else {
            fputs("PhotogrammetrySession is not supported on this Mac.\n", stderr)
            exit(1)
        }

        let detail: PhotogrammetrySession.Request.Detail
        switch detailArg {
        case "reduced": detail = .reduced
        case "full": detail = .full
        default: detail = .medium
        }

        let usdzURL = outputOBJ.deletingPathExtension().appendingPathExtension("usdz")

        // Pass 1: Object masking + unordered matching at requested detail
        let p1 = await runPass(inputURL: inputURL, usdzURL: usdzURL, outputOBJ: outputOBJ, detail: detail, masking: true, sequential: false)
        if p1.ok { exit(0) }

        // Pass 2: Disable object masking (helps when small/shiny items or plain backgrounds fail Error 6)
        let p2 = await runPass(inputURL: inputURL, usdzURL: usdzURL, outputOBJ: outputOBJ, detail: .reduced, masking: false, sequential: false)
        if p2.ok { exit(0) }

        fputs("\(p2.error)\n", stderr)
        exit(1)
    }
}

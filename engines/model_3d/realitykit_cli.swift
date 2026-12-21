import Foundation
import ModelIO
import RealityKit

@main
struct RealityKitCLI {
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

        do {
            var config = PhotogrammetrySession.Configuration()
            config.featureSensitivity = .high
            config.sampleOrdering = .unordered
            config.isObjectMaskingEnabled = true

            let session = try PhotogrammetrySession(input: inputURL, configuration: config)
            try session.process(requests: [.modelFile(url: usdzURL, detail: detail)])

            for try await output in session.outputs {
                switch output {
                case .requestComplete(_, let result):
                    if case .modelFile(let url) = result {
                        let asset = MDLAsset(url: url)
                        try asset.export(to: outputOBJ)
                        print("REALITYKIT_OK \(outputOBJ.path)")
                        exit(0)
                    }
                case .requestError(_, let error):
                    fputs("Photogrammetry failed: \(error.localizedDescription)\n", stderr)
                    exit(1)
                case .processingCancelled:
                    fputs("Photogrammetry cancelled.\n", stderr)
                    exit(1)
                case .invalidSample(let id, let reason):
                    fputs("Skipped sample \(id): \(reason)\n", stderr)
                default:
                    break
                }
            }
        } catch {
            fputs("RealityKit error: \(error.localizedDescription)\n", stderr)
            exit(1)
        }
    }
}

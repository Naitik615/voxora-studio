import Foundation
import ModelIO
import CoreVideo
import ImageIO
import CoreGraphics
import RealityKit

@main
struct RealityKitCLI {
    static func buffer(_ url: URL, mask: Bool) throws -> CVPixelBuffer {
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
            throw NSError(domain: "Voxora", code: 1, userInfo: [NSLocalizedDescriptionKey: "Cannot read image or mask: \(url.lastPathComponent)"])
        }
        var output: CVPixelBuffer?
        let format = mask ? kCVPixelFormatType_OneComponent8 : kCVPixelFormatType_32BGRA
        let status = CVPixelBufferCreate(kCFAllocatorDefault, image.width, image.height, format, nil, &output)
        guard status == kCVReturnSuccess, let output else { throw NSError(domain: "Voxora", code: 2) }
        CVPixelBufferLockBaseAddress(output, [])
        defer { CVPixelBufferUnlockBaseAddress(output, []) }
        let space = mask ? CGColorSpaceCreateDeviceGray() : CGColorSpaceCreateDeviceRGB()
        let info = mask ? CGImageAlphaInfo.none.rawValue : CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
        guard let context = CGContext(data: CVPixelBufferGetBaseAddress(output), width: image.width, height: image.height,
                                      bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(output),
                                      space: space, bitmapInfo: info) else { throw NSError(domain: "Voxora", code: 3) }
        context.interpolationQuality = .none
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        return output
    }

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

            let files = try FileManager.default.contentsOfDirectory(at: inputURL, includingPropertiesForKeys: nil)
                .filter { $0.pathExtension == "png" && !$0.lastPathComponent.hasSuffix("_mask.png") }
                .sorted { $0.lastPathComponent < $1.lastPathComponent }
            var samples: [PhotogrammetrySample] = []
            for (index, url) in files.enumerated() {
                let image = try buffer(url, mask: false)
                // Python stages img_000.png and img_000_mask.png.
                let actualMaskURL = url.deletingLastPathComponent().appendingPathComponent(url.deletingPathExtension().lastPathComponent + "_mask.png")
                let objectMask = try buffer(actualMaskURL, mask: true)
                guard CVPixelBufferGetWidth(image) == CVPixelBufferGetWidth(objectMask),
                      CVPixelBufferGetHeight(image) == CVPixelBufferGetHeight(objectMask) else {
                    throw NSError(domain: "Voxora", code: 4, userInfo: [NSLocalizedDescriptionKey: "Mask dimensions differ from photograph."])
                }
                var sample = PhotogrammetrySample(id: index, image: image)
                sample.objectMask = objectMask
                samples.append(sample)
            }
            guard samples.count >= 12 else { throw NSError(domain: "Voxora", code: 5, userInfo: [NSLocalizedDescriptionKey: "At least 12 masked images required."]) }
            let session = try PhotogrammetrySession(input: samples, configuration: config)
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

        // Never disable supplied jewelry masks or silently reduce detail.
        fputs("\(p1.error)\n", stderr)
        exit(1)
    }
}

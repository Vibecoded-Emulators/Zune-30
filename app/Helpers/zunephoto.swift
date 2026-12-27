// SPDX-License-Identifier: GPL-2.0-only
// zunephoto - make a photo ready for the Zune.
// usage: zunephoto <photo> <out folder>
// Writes photo.jpg (at most 1280 pixels: the Zune cannot show the largest
// ones), upright and in sRGB, and small.jpg for the media manager.  Prints the
// day it was taken, as yyyy-mm-dd, if the photo says so.
import Foundation
import ImageIO
import UniformTypeIdentifiers

let arguments = CommandLine.arguments
guard arguments.count == 3,
      let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: arguments[1]) as CFURL, nil),
      CGImageSourceGetCount(source) > 0 else { exit(1) }
let index = CGImageSourceGetPrimaryImageIndex(source)

func write(_ name: String, _ size: Int) -> Bool {
    let options = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceThumbnailMaxPixelSize: size,
                   kCGImageSourceCreateThumbnailWithTransform: true] as CFDictionary
    guard let image = CGImageSourceCreateThumbnailAtIndex(source, index, options),
          let context = CGContext(data: nil, width: image.width, height: image.height, bitsPerComponent: 8,
                                  bytesPerRow: 0, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                  bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return false }
    let all = CGRect(x: 0, y: 0, width: image.width, height: image.height)
    context.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))   // behind transparent parts
    context.fill(all)
    context.draw(image, in: all)
    let url = URL(fileURLWithPath: arguments[2]).appendingPathComponent(name) as CFURL
    guard let flat = context.makeImage(),
          let out = CGImageDestinationCreateWithURL(url, UTType.jpeg.identifier as CFString, 1, nil) else { return false }
    CGImageDestinationAddImage(out, flat, [kCGImageDestinationLossyCompressionQuality: 0.85] as CFDictionary)
    return CGImageDestinationFinalize(out)
}

guard write("photo.jpg", 1280), write("small.jpg", 240) else { exit(1) }
let properties = CGImageSourceCopyPropertiesAtIndex(source, index, nil) as? [CFString: Any]
let exif = properties?[kCGImagePropertyExifDictionary] as? [CFString: Any]
let tiff = properties?[kCGImagePropertyTIFFDictionary] as? [CFString: Any]
if let taken = (exif?[kCGImagePropertyExifDateTimeOriginal] ?? tiff?[kCGImagePropertyTIFFDateTime]) as? String {
    print(taken.prefix(10).replacingOccurrences(of: ":", with: "-"))
}

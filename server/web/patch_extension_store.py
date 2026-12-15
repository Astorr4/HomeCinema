"""Hide paid and CUB Premium entries from the extensions storefront."""


def patch(source):
    original = """      key: "filtered",
      value: function filtered() {
        return this.data.filter(function (p) {"""
    replacement = """      key: "filtered",
      value: function filtered() {
        var storefront = this.params.type === 'extensions';
        var category = this.params.hpu || '';
        return this.data.filter(function (p) {
          if (storefront) {
            // Same price codes as the store badges: free, shareware, paid.
            var price = parseInt(p.price, 10);
            if (price === 1 || price === 2 || p.premium ||
                /^(?:cub[-_])?premium$/i.test(category) ||
                /\\bcub[\\s_-]+premium\\b/i.test(p.name || '')) return false;
          }"""
    if source.count(original) != 1:
        raise ValueError("Expected one extensions storefront filter")
    return source.replace(original, replacement, 1)

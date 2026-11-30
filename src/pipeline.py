from src import features, load, transform, validate


def main():
    print("=== Load ===")
    load.main()
    print("\n=== Transform ===")
    transform.main()
    print("\n=== Validate ===")
    validate.main()
    print("\n=== Features ===")
    features.main()


if __name__ == "__main__":
    main()
from django.utils.text import slugify
from rest_framework import serializers

from apps.catalog.models import Category, Product
from apps.catalog.services import (
    allocate_slug,
    validate_category_parent,
    validate_product_image,
    validate_sibling_name,
)


class CategorySerializer(serializers.ModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    parent_name = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = [
            "id",
            "name",
            "slug",
            "parent",
            "parent_name",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "parent_name", "created_at", "updated_at"]

    def get_parent_name(self, obj):
        if obj.parent_id is None:
            return None
        return obj.parent.name

    def validate_slug(self, value):
        if not value:
            return ""
        slug = slugify(value)
        if not slug:
            raise serializers.ValidationError("Enter a valid slug.")
        queryset = Category.objects.filter(slug=slug)
        if self.instance is not None and self.instance.pk:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError("This slug is already in use.")
        return slug

    def validate(self, attrs):
        parent = attrs.get("parent", getattr(self.instance, "parent", None))
        name = attrs.get("name", getattr(self.instance, "name", ""))
        validate_category_parent(self.instance, parent)
        validate_sibling_name(name, parent, self.instance)
        return attrs

    def create(self, validated_data):
        if not validated_data.get("slug"):
            validated_data["slug"] = allocate_slug(validated_data["name"])
        return super().create(validated_data)

    def update(self, instance, validated_data):
        # A blank slug on update means "generate one", as on create; never store "".
        if "slug" in validated_data and not validated_data["slug"]:
            validated_data["slug"] = allocate_slug(validated_data.get("name", instance.name))
        return super().update(instance, validated_data)


class ProductSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    preferred_supplier_name = serializers.SerializerMethodField()
    barcode = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=64)

    class Meta:
        model = Product
        fields = [
            "id",
            "sku",
            "barcode",
            "name",
            "description",
            "category",
            "category_name",
            "preferred_supplier",
            "preferred_supplier_name",
            "cost_price",
            "selling_price",
            "reorder_level",
            "unit",
            "is_active",
            "image",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "category_name", "preferred_supplier_name", "created_at", "updated_at"]

    def validate_sku(self, value):
        return value.strip().upper()

    def validate_barcode(self, value):
        # The explicit field drops the model's unique validator, so check it here
        # instead of letting the database raise an IntegrityError (a 500).
        barcode = (value or "").strip() or None
        if barcode is not None:
            queryset = Product.objects.filter(barcode=barcode)
            if self.instance is not None and self.instance.pk:
                queryset = queryset.exclude(pk=self.instance.pk)
            if queryset.exists():
                raise serializers.ValidationError("A product with this barcode already exists.")
        return barcode

    def validate_category(self, category):
        current_id = getattr(self.instance, "category_id", None)
        if not category.is_active and category.pk != current_id:
            raise serializers.ValidationError("Choose an active category.")
        return category

    def get_preferred_supplier_name(self, obj):
        if obj.preferred_supplier_id is None:
            return None
        return obj.preferred_supplier.name

    def validate_preferred_supplier(self, supplier):
        if supplier is None:
            return supplier
        current_id = getattr(self.instance, "preferred_supplier_id", None)
        if not supplier.is_active and supplier.pk != current_id:
            raise serializers.ValidationError("Choose an active supplier.")
        return supplier

    def validate_image(self, image):
        if image in (None, ""):
            return image
        validate_product_image(image)
        return image
